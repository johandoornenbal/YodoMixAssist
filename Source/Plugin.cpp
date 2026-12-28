#include <juce_audio_utils/juce_audio_utils.h>
#include "OutputMeter.h"

using namespace juce;
namespace {
const Colour cream(0xfff4eddb), ink(0xff19221e), gold(0xffd7ac61), sage(0xffb5c6b7);

class MixProcessor final : public AudioProcessor {
public:
    MixProcessor() : AudioProcessor(BusesProperties().withInput("In", AudioChannelSet::stereo(), true)
                                                    .withOutput("Out", AudioChannelSet::stereo(), true)) {}
    std::atomic<float> peaks[2] {{0.f},{0.f}};
    void prepareToPlay(double,int) override { peaks[0]=0; peaks[1]=0; }
    void releaseResources() override {}
    bool isBusesLayoutSupported(const BusesLayout& l) const override {
        return l.getMainInputChannelSet()==AudioChannelSet::stereo()
            && l.getMainOutputChannelSet()==AudioChannelSet::stereo();
    }
    template<typename T> void meter(const AudioBuffer<T>& b) {
        if (b.getNumSamples()==0) return;
        for(int c=0;c<jmin(2,b.getNumChannels());++c) {
            float v=static_cast<float>(b.getMagnitude(c,0,b.getNumSamples()));
            auto old=peaks[c].load(std::memory_order_relaxed);
            while(old<v && !peaks[c].compare_exchange_weak(old,v,std::memory_order_relaxed)) {}
        }
    }
    void processBlock(AudioBuffer<float>& b,MidiBuffer&) override { meter(b); }
    void processBlock(AudioBuffer<double>& b,MidiBuffer&) override { meter(b); }
    bool supportsDoublePrecisionProcessing() const override { return true; }
    const String getName() const override { return "YodoMixAssist"; }
    bool acceptsMidi() const override { return false; }
    bool producesMidi() const override { return false; }
    bool isMidiEffect() const override { return false; }
    double getTailLengthSeconds() const override { return 0; }
    int getNumPrograms() override { return 1; }
    int getCurrentProgram() override { return 0; }
    void setCurrentProgram(int) override {}
    const String getProgramName(int) override { return {}; }
    void changeProgramName(int,const String&) override {}
    CriticalSection settingsLock;
    String model,effort;
    std::atomic<unsigned> restored{0};
    void getStateInformation(MemoryBlock& b) override {
        const ScopedLock lock(settingsLock);
        XmlElement settings("CodexSettings");
        settings.setAttribute("model",model);
        settings.setAttribute("effort",effort);
        copyXmlToBinary(settings,b);
    }
    void setStateInformation(const void* data,int bytes) override {
        const ScopedLock lock(settingsLock);
        ++restored;
        model.clear();
        effort.clear();
        if(auto xml=getXmlFromBinary(data,bytes); xml && xml->hasTagName("CodexSettings")) {
            model=xml->getStringAttribute("model");
            effort=xml->getStringAttribute("effort");
        }
    }
    bool hasEditor() const override { return true; }
    AudioProcessorEditor* createEditor() override;
};

class MixEditor final : public AudioProcessorEditor, private Timer {
    MixProcessor& mix;
    OutputMeter left{"LEFT"}, right{"RIGHT"};
    struct Instruction final : TextEditor {
        bool keyPressed(const KeyPress& key) override {
            if (key.getKeyCode()==KeyPress::returnKey) {
                if (isReadOnly()) return true;
                if (key.getModifiers().isShiftDown()) insertTextAtCaret("\n");
                else if (onReturnKey) onReturnKey();
                return true;
            }
            return TextEditor::keyPressed(key);
        }
    } prompt;
    TextEditor report;
    ComboBox modelMenu, effortMenu;
    var catalog;
    const StringArray efforts{"","low","medium","high","xhigh"};
    const StringArray labels{"Default","Low","Medium","High","Extra High"};
    String lastRun="No preview yet";
    bool awaitingPreview=false;
    unsigned revision=0;
    void readSettings() {
        const ScopedLock lock(mix.settingsLock);
        revision=mix.restored.load();
        modelMenu.setText(mix.model.isEmpty()?String("CLI default"):mix.model,dontSendNotification);
        fillEfforts(mix.effort);
    }

    String modelId() const {
        auto text=modelMenu.getText().trim();
        return text=="CLI default" ? String() : text;
    }
    void fillEfforts(String current) {
        effortMenu.clear(dontSendNotification);
        auto available=catalog.getProperty(Identifier(modelId().isEmpty()?String("default"):modelId()),var());
        for(int i=0;i<efforts.size();++i)
            if(i==0 || !available.isArray() || available.getArray()->contains(var(efforts[i])))
                effortMenu.addItem(labels[i],i+1);
        int id=efforts.indexOf(current)+1;
        effortMenu.setSelectedId(effortMenu.indexOfItemId(id)>=0?id:1,dontSendNotification);
    }
    void saveSettings() {
        {
            const ScopedLock lock(mix.settingsLock);
            mix.model=modelId();
            mix.effort=efforts[effortMenu.getSelectedId()-1];
        }
        mix.updateHostDisplay(AudioProcessorListener::ChangeDetails().withNonParameterStateChanged(true));
        if(plan.isObject()) reset();
    }
    TextButton analyse{"Analyse tracks"}, runRequest{"Run assistant"}, rollback{"Roll back"};
    bool includeAnalysis=false;
    TextButton scan{"Scan tracks"}, preview{"Preview with Codex"}, apply{"Apply changes"}, clear{"Clear"};
    ChildProcess helper;
    File folder=File::getSpecialLocation(File::userHomeDirectory)
                    .getChildFile("Library/Application Support/YodoMixAssist");
    File exchange;
    var plan;
    String status="READY";
    float levels[2]{};
    bool busy=false;
public:
    explicit MixEditor(MixProcessor& p) : AudioProcessorEditor(p),mix(p) {
        setSize(954,690);
        catalog=JSON::parse(folder.getChildFile("models.json").loadFileAsString());
        modelMenu.setComponentID("model");
        effortMenu.setComponentID("effort");
        for(auto* menu : {&modelMenu,&effortMenu}) {
            addAndMakeVisible(menu);
            menu->setColour(ComboBox::backgroundColourId,ink);
            menu->setColour(ComboBox::textColourId,cream);
            menu->setColour(ComboBox::arrowColourId,gold);
            menu->setColour(ComboBox::outlineColourId,sage.withAlpha(.4f));
        }
        modelMenu.setBounds(101,83,268,33);
        effortMenu.setBounds(475,83,157,33);
        modelMenu.setEditableText(true);
        modelMenu.addItem("CLI default",1);
        if(auto* obj=catalog.getDynamicObject())
            for(const auto& item:obj->getProperties())
                modelMenu.addItem(item.name.toString(),modelMenu.getNumItems()+1);
        readSettings();
        modelMenu.onChange=[this]{
            fillEfforts(efforts[effortMenu.getSelectedId()-1]);
            saveSettings();
        };
        effortMenu.onChange=[this]{ saveSettings(); };
        for (auto* editor : {static_cast<TextEditor*>(&prompt),&report}) {
            addAndMakeVisible(editor);
            editor->setMultiLine(true,true);
            editor->setFont(FontOptions(17.f));
            editor->setIndents(14,12);
            editor->setColour(TextEditor::backgroundColourId,ink);
            editor->setColour(TextEditor::outlineColourId,cream.withAlpha(.15f));
            editor->setColour(TextEditor::focusedOutlineColourId,gold);
            editor->setColour(TextEditor::textColourId,cream);
            editor->setColour(TextEditor::highlightColourId,gold.withAlpha(.4f));
        }
        report.setReadOnly(true);
        prompt.setInputRestrictions(1200);
        prompt.setReturnKeyStartsNewLine(true);
        prompt.setTextToShowWhenEmpty("Try: Lower the lead vocal by 1.5 dB and pan Guitar L 30% left.",sage);
        prompt.setBounds(30,174,602,86);
        report.setBounds(30,362,602,191);
        for(auto* b : {&scan,&analyse,&preview,&apply,&clear,&runRequest,&rollback}) {
            addAndMakeVisible(b);
            bool primary=b==&runRequest || b==&rollback;
            b->setColour(TextButton::buttonColourId,primary?gold:Colour(0xff404e45));
            b->setColour(TextButton::textColourOffId,primary?ink:cream);
        }
        scan.setBounds(30,273,135,36);
        analyse.setBounds(176,273,152,36);
        runRequest.setBounds(339,273,293,36);
        preview.setBounds(141,567,164,36);
        rollback.setBounds(471,567,161,36);
        clear.setBounds(30,567,100,36);
        apply.setBounds(316,567,144,36);
        addAndMakeVisible(left); addAndMakeVisible(right);
        left.setBounds(677,174,248,190);
        right.setBounds(677,379,248,190);
        scan.onClick=[this]{ includeAnalysis=false; send("scan"); };
        analyse.onClick=[this]{ send("analyse"); };
        prompt.onReturnKey=[this]{ if(prompt.getText().trim().isNotEmpty()) send("ask"); };
        runRequest.onClick=[this]{ send("ask"); };
        rollback.onClick=[this]{ send("rollback"); };
        preview.onClick=[this]{ send("preview"); };
        apply.onClick=[this]{ if(plan.isObject()) send("apply"); };
        clear.onClick=[this]{ includeAnalysis=false; prompt.clear(); reset(); };
        prompt.onTextChange=[this]{
            if(plan.isObject()) reset();
            preview.setEnabled(!busy && prompt.getText().trim().isNotEmpty());
            runRequest.setEnabled(preview.isEnabled());
        };
        reset();
        startTimerHz(24);
    }
    ~MixEditor() override {
        stopTimer();
        if(!busy && exchange!=File()) exchange.deleteFile();
    }
    void reset() {
        plan=var();
        show("READY","Stop REAPER and choose Analyse tracks for a local report.\n\nTry: Can you please balance the tracks?\nEnter runs requests and applies edits. Click Roll back to revert. Shift + Enter adds a line. Apply is available after a preview proposes edits.");
    }
    void show(String label,String text) {
        status=label;
        report.setText(text,false);
        report.setCaretPosition(0);
        prompt.setReadOnly(busy);
        modelMenu.setEnabled(!busy);
        effortMenu.setEnabled(!busy);
        scan.setEnabled(!busy);
        analyse.setEnabled(!busy);
        clear.setEnabled(!busy);
        preview.setEnabled(!busy && prompt.getText().trim().isNotEmpty());
        runRequest.setEnabled(preview.isEnabled());
        rollback.setEnabled(!busy && folder.getChildFile("rollback.json").existsAsFile());
        apply.setEnabled(!busy && plan.isObject());
        repaint();
    }
    void send(const String& action) {
        if(busy) return;
        auto python=folder.getChildFile("venv/bin/python");
        auto script=folder.getChildFile("assist.py");
        if(!python.existsAsFile() || !script.existsAsFile()) {
            show("SETUP","Run scripts/setup-assistant-mac.sh from the YodoMixAssist project, then restart REAPER.");
            return;
        }
        var request(new DynamicObject());
        auto* obj=request.getDynamicObject();
        obj->setProperty("action",action);
        awaitingPreview=action=="preview" || action=="ask";
        if(awaitingPreview) {
            obj->setProperty("prompt",prompt.getText().trim());
            obj->setProperty("model",modelId());
            obj->setProperty("effort",efforts[effortMenu.getSelectedId()-1]);
            lastRun="Waiting for Codex";
        }
        if(action=="preview" && includeAnalysis) obj->setProperty("measure",true);
        if(action=="apply") obj->setProperty("plan",plan);
        plan=var();
        exchange=folder.getChildFile(Uuid().toString()+".json");
        if(!exchange.replaceWithText(JSON::toString(request,true,16))
           || !helper.start(StringArray{python.getFullPathName(),script.getFullPathName(),exchange.getFullPathName()},0)) {
            exchange.deleteFile();
            if(awaitingPreview) lastRun="Request failed";
            show("SETUP","Could not start the companion. Rerun scripts/setup-assistant-mac.sh.");
            return;
        }
        busy=true;
        show("WORKING",action=="analyse"?"Measuring post-fader audio locally. Keep REAPER stopped during the render dry run.":
             action=="rollback"?"Checking the session and restoring the last changes...":
             action=="ask"?"Running request. Mix edits apply automatically. Keep REAPER stopped.":
             action=="preview"?"Preparing a preview. Balance requests measure audio first. Please keep this project open and stopped.":
             action=="apply"?"Checking the session and applying edits. Measured previews also run a second analysis...":"Reading REAPER tracks locally...");
    }
    void timerCallback() override {
        for(int c=0;c<2;++c) {
            levels[c]=jmax(mix.peaks[c].exchange(0.f),levels[c]*.91f);
            (c==0?left:right).setPeak(levels[c]);
        }
        if(!busy && revision!=mix.restored.load()) {
            readSettings();
            reset();
        }
        if(!busy || helper.isRunning()) return;
        busy=false;
        auto answer=JSON::parse(exchange.loadFileAsString());
        exchange.deleteFile();
        if(awaitingPreview) {
            const auto info=answer.getProperty("codex",var());
            lastRun=info.getProperty("model","Model unreported").toString();
            if(info.hasProperty("effort"))
                lastRun+="    /    "+info["effort"].toString();
            if(answer.hasProperty("error")) lastRun="Request failed";
            awaitingPreview=false;
        }
        if(revision!=mix.restored.load()) {
            readSettings();
            plan=var();
            show("SETTINGS","Project settings changed during the request. Check the session and preview again.");
            return;
        }
        plan=answer.hasProperty("text") ? answer.getProperty("plan",var()) : var();
        if(answer.hasProperty("text")) {
            auto result=answer.getProperty("status","READY").toString();
            includeAnalysis=(result=="ANALYSIS");
            show(plan.isObject()?String("REVIEW"):result,answer["text"].toString());
        }
        else
            show("CHECK SETUP",answer.getProperty("error","Companion failed. Run the Terminal connection test.").toString());
    }
    void paint(Graphics& g) override {
        g.setGradientFill(ColourGradient(Colour(0xff343d36),0,65,ink,0,610,false));
        g.fillAll();
        g.setColour(cream); g.fillRect(0,0,954,68);
        auto label=[&](String s,int x,int y,int w,float size,Colour colour,int align=Justification::centredLeft) {
            g.setColour(colour); g.setFont(FontOptions(size,Font::bold));
            g.drawText(s,x,y,w,26,align);
        };
        label("YodoMixAssist",28,20,250,31,ink);
        label("DOORNENBAL   /   AUDIO",279,22,230,13,ink);
        label("REAPER    /    CODEX",685,21,238,15,ink,Justification::centredRight);
        g.setColour(cream.withAlpha(.15f)); g.fillRect(654,88,1,516);
        label("MODEL",30,86,68,14,gold);
        label("REASONING",382,86,90,14,gold);
        label("LAST REQUEST    /    "+lastRun,30,614,894,15,cream);
        label("MIX INSTRUCTION",30,139,240,15,gold);
        label("ENTER   /   RUN + APPLY",401,139,231,13,sage,Justification::centredRight);
        label("SESSION   /   REPORT",30,327,260,15,gold);
        label(status,390,327,242,14,sage,Justification::centredRight);
        label("MASTER   /   STEREO",677,139,248,15,gold,Justification::centred);
        label("SAMPLE PEAK     /     dBFS",676,575,250,13,sage,Justification::centred);
        label("Codex receives prompts and preferences. Mix requests may include track data and measurements. Audio stays local.",30,648,900,14,sage);
    }
};
AudioProcessorEditor* MixProcessor::createEditor() { return new MixEditor(*this); }
}
AudioProcessor* JUCE_CALLTYPE createPluginFilter() { return new MixProcessor(); }
