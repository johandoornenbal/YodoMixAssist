// One fresh instance per signal. Never connects to an audio device.
#include <juce_audio_processors/juce_audio_processors.h>
#include <juce_audio_formats/juce_audio_formats.h>
#include "MeterDSP.h"
#include <iostream>

using namespace juce;
struct Clock final : AudioPlayHead {
    PositionInfo info;
    Optional<PositionInfo> getPosition() const override { return info; }
};

int main(int argc, char** argv) {
    if (argc != 4) return 1;
    ScopedJuceInitialiser_GUI gui;
    File folder(argv[3]);
    WavAudioFormat wav;
    std::unique_ptr<AudioFormatReader> reader(wav.createReaderFor(new FileInputStream(File(argv[2])), true));
    if (!reader || reader->numChannels != 2 || reader->lengthInSamples < 1) return 2;
    const auto rate = reader->sampleRate;
    constexpr int block = 512;
    Clock clock;
    std::unique_ptr<AudioPluginFormat> format;
    std::unique_ptr<AudioPluginInstance> instance;
    std::unique_ptr<AudioProcessorEditor> editor;
    yodo::SpectrumTap tap;
    yodo::Spectrum spectrum;
    spectrum.prepare(rate);
    auto next = (int64) spectrum.windowSize();
    auto result = new DynamicObject();
    var output(result);
    if (String(argv[1]) != "pink") {
        OwnedArray<PluginDescription> types;
       #if JUCE_MAC && JUCE_PLUGINHOST_AU
        if (File(argv[1]).hasFileExtension("component"))
            format = std::make_unique<AudioUnitPluginFormat>();
        else
       #endif
            format = std::make_unique<VST3PluginFormat>();
        format->findAllTypesForFile(types, argv[1]);
        if (types.size()!=1 || types[0]->isInstrument) return 3;
        String error;
        instance = format->createInstanceFromDescription(*types[0], rate, block, error);
        if (!instance || instance->getTotalNumInputChannels()!=2 || instance->getTotalNumOutputChannels()!=2) return 4;
        result->setProperty("version", types[0]->version);
        result->setProperty("plugin", types[0]->name);
        instance->setPlayHead(&clock);
        instance->setRateAndBufferSizeDetails(rate, block);
        instance->prepareToPlay(rate, block);
       #if JUCE_LINUX
        const bool showEditor = std::getenv("DISPLAY") != nullptr;
       #else
        const bool showEditor = true;
       #endif
        if (showEditor && instance->hasEditor()) {
            editor.reset(instance->createEditorIfNeeded());
            if (editor) {
                editor->addToDesktop(ComponentPeer::windowIsTemporary);
                editor->centreWithSize(editor->getWidth(), editor->getHeight());
                editor->setVisible(true);
                MessageManager::getInstance()->runDispatchLoopUntil(200);
            }
        }
    }
    MidiBuffer midi;
    AudioBuffer<float> audio(2, block);
    const auto start = Time::getMillisecondCounterHiRes();
    Array<var> frames;
    double peak=0, ll=0, rr=0, lr=0;
    for (int64 pos=0; pos<reader->lengthInSamples;) {
        const int n = (int) jmin<int64>(block, reader->lengthInSamples-pos);
        audio.setSize(2,n,false,false,true);
        if (!reader->read(&audio,0,n,pos,true,true)) return 5;
        auto l=audio.getReadPointer(0), r=audio.getReadPointer(1);
        for (int j=0;j<n;++j) {
            ll+=l[j]*l[j]; rr+=r[j]*r[j]; lr+=l[j]*r[j];
            peak=std::max({peak,std::abs((double)l[j]),std::abs((double)r[j])});
        }
        clock.info.setIsPlaying(true);
        clock.info.setTimeInSamples(pos);
        clock.info.setTimeInSeconds(pos/rate);
        pos+=n;
        if (!instance) {
            tap.push(l,r,n);
            while (next<=pos) {
                if (!spectrum.updateAt(tap,next,true)) return 6;
                next+=std::lround(rate/12.);
            }
            continue;
        }
        midi.clear();
        instance->processBlock(audio,midi);
        auto mm=MessageManager::getInstance();
        const int wait=(int)(start+pos*1000./rate-Time::getMillisecondCounterHiRes());
        if (wait>0) mm->runDispatchLoopUntil(wait);
        if (pos==reader->lengthInSamples || pos/rate >= (frames.size()+1)*.5) {
            mm->runDispatchLoopUntil(10);
            auto frame=new DynamicObject();
            frames.add(var(frame));
            for (auto* p:instance->getParameters()) {
                auto id="p"+String(p->getParameterIndex());
                auto field=new DynamicObject();
                frame->setProperty(id,var(field));
                field->setProperty("label",p->getName(80));
                field->setProperty("unit",p->getLabel());
                field->setProperty("value",p->getValue());
                field->setProperty("display",p->getCurrentValueAsText());
                field->setProperty("automatable",p->isAutomatable());
                field->setProperty("category",(int)p->getCategory());
            }
            if (editor && (frames.size()==1 || pos==reader->lengthInSamples)) {
                auto image=createSnapshotOfNativeWindow(editor->getWindowHandle());
                if (image.isValid()) {
                    FileOutputStream out(folder.getChildFile(pos==reader->lengthInSamples?"end.png":"early.png"));
                    PNGImageFormat().writeImageToStream(image,out);
                }
            }
        }
    }
    if (instance) {
        result->setProperty("frames",frames);
        editor.reset();
        instance->releaseResources();
    } else {
        auto match=spectrum.averageMatch();
        if (match.valid()) result->setProperty("avg",match.score);
    }
    result->setProperty("peak",peak);
    result->setProperty("rms",std::sqrt((ll+rr)/(2*reader->lengthInSamples)));
    result->setProperty("correlation",ll*rr>0?lr/std::sqrt(ll*rr):0.);
    return folder.getChildFile("result.json").replaceWithText(JSON::toString(output)) ? 0 : 7;
}
