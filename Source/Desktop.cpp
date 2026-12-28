#include <juce_gui_basics/juce_gui_basics.h>

namespace {
using namespace juce;
const Colour cream{0xfff4eddb}, ink{0xff19221e}, gold{0xffd7ac61}, sage{0xffb5c6b7};
const Colour panel{0xff111a15}, control{0xff404e45};

class ConsoleStyle final : public LookAndFeel_V4 {
public:
    ConsoleStyle() {
        setColour(TextEditor::backgroundColourId, panel);
        setColour(TextEditor::textColourId, cream);
        setColour(TextEditor::outlineColourId, sage.withAlpha(.3f));
        setColour(TextEditor::focusedOutlineColourId, gold);
        setColour(TextEditor::highlightColourId, gold.withAlpha(.4f));
        setColour(CaretComponent::caretColourId, cream);
        setColour(ComboBox::backgroundColourId, panel);
        setColour(ComboBox::textColourId, cream);
        setColour(ComboBox::outlineColourId, sage.withAlpha(.3f));
        setColour(ComboBox::arrowColourId, gold);
        setColour(PopupMenu::backgroundColourId, panel);
        setColour(PopupMenu::textColourId, cream);
        setColour(PopupMenu::highlightedBackgroundColourId, control);
        setColour(PopupMenu::highlightedTextColourId, cream);
        setColour(Label::textColourId, cream);
    }

    void drawButtonBackground(Graphics& g, Button& button, const Colour& background,
                              bool hovered, bool down) override {
        auto bounds = button.getLocalBounds().toFloat().reduced(.6f);
        auto face = button.isEnabled() ? background : control.darker(.35f);
        if (down) face = face.darker(.18f);
        else if (hovered) face = face.brighter(.10f);
        g.setGradientFill(ColourGradient(face.brighter(.12f), 0, bounds.getY(),
                                        face.darker(.13f), 0, bounds.getBottom(), false));
        g.fillRoundedRectangle(bounds, 5);
        g.setColour(button.hasKeyboardFocus(false) ? gold : cream.withAlpha(.22f));
        g.drawRoundedRectangle(bounds, 5, 1);
    }
};

class Instructions final : public TextEditor {
public:
    std::function<void()> submit;
    bool keyPressed(const KeyPress& key) override {
        if (key.getKeyCode() == KeyPress::returnKey && key.getModifiers().isCommandDown()) {
            if (submit) submit();
            return true;
        }
        return TextEditor::keyPressed(key);
    }
};

class Console final : public Component, private Timer {
public:
    explicit Console(PropertiesFile& preferences) : settings(preferences) {
        setLookAndFeel(&style);
        for (auto* editor : {static_cast<TextEditor*>(&instructions), &report}) {
            editor->setMultiLine(true, true);
            editor->setReturnKeyStartsNewLine(true);
            editor->setFont(FontOptions(17.0f));
            editor->setIndents(12, 10);
            addAndMakeVisible(editor);
        }
        instructions.setTitle("Mix instructions");
        instructions.setTextToShowWhenEmpty("Describe what to measure or change in REAPER.", sage);
        report.setReadOnly(true);
        report.setTitle("Session report");
        report.setTextToShowWhenEmpty("Scan REAPER to see the active project and tracks.", sage);
        for (auto* box : {&model, &effort, &reference}) {
            addAndMakeVisible(box);
            box->setJustificationType(Justification::centredLeft);
        }
        model.setEditableText(true);
        reference.setEditableText(true);
        reference.setTextWhenNothingSelected("Choose or name a reference");
        auto catalog = JSON::parse(companion.getChildFile("models.json"));
        if (auto* models = catalog.getDynamicObject())
            for (const auto& entry : models->getProperties())
                model.addItem(entry.name.toString(), model.getNumItems() + 1);
        model.setText(settings.getValue("model"), dontSendNotification);
        model.setTextWhenNothingSelected("CLI default");
        for (int i = 0; i < efforts.size(); ++i)
            effort.addItem(effortNames[i], i + 1);
        effort.setSelectedId(jmax(1, efforts.indexOf(settings.getValue("effort")) + 1));
        for (auto* editor : {&source, &target, &processor}) {
            addAndMakeVisible(editor);
            editor->setFont(FontOptions(16.0f));
        }
        source.setInputRestrictions(4, "0123456789");
        target.setInputRestrictions(4, "0123456789");
        source.setText("1");
        target.setText("2");
        processor.setText("Michelangelo");

        for (auto* button : {&assistant, &referenceTab, &run, &capture, &match, &refresh, &scan, &analyse, &rollback})
            addAndMakeVisible(button);
        assistant.onClick = [this] { showReference(false); };
        referenceTab.onClick = [this] { showReference(true); };
        run.onClick = instructions.submit = [this] { ask(); };
        capture.onClick = [this] { referenceAction("capture_reference"); };
        match.onClick = [this] { referenceAction("match_reference"); };
        refresh.onClick = [this] { request("list_references"); };
        scan.onClick = [this] { request("scan"); };
        analyse.onClick = [this] { request("analyse"); };
        rollback.onClick = [this] { request("rollback"); };
        showReference(false);
        request("list_references");
    }

    ~Console() override { setLookAndFeel(nullptr); }
    bool isBusy() const { return busy; }
    void notice(const String& text) { status = text; repaint(); }

    void paint(Graphics& g) override {
        g.setGradientFill(ColourGradient(Colour(0xff343d36), 0, 68, ink, 0,
                                         static_cast<float>(getHeight()), false));
        g.fillAll();
        g.setColour(cream);
        g.fillRect(0, 0, getWidth(), 68);
        draw(g, "YodoMixAssist", {28, 12, 290, 44}, 31, ink);
        draw(g, "DOORNENBAL   /   AUDIO", {getWidth()-260, 12, 232, 44}, 14, ink, Justification::centredRight);
        for (int x : {12, getWidth()-16}) {
            g.setColour(panel);
            g.fillEllipse(static_cast<float>(x), 78, 5, 5);
            g.setColour(sage.withAlpha(.5f));
            g.drawLine(static_cast<float>(x+1), 81, static_cast<float>(x+4), 79);
        }
        auto label = [&](const String& text, Rectangle<int> bounds) { draw(g, text, bounds, 13, gold); };
        if (referenceMode) {
            g.setColour(panel.withAlpha(.45f));
            g.fillRoundedRectangle(capturePanel.toFloat(), 7);
            g.fillRoundedRectangle(matchPanel.toFloat(), 7);
            label("REFERENCE NAME", cap(reference));
            label("SOURCE TRACK", cap(source));
            label("TARGET TRACK", cap(target));
            label("EQ PLUGIN", cap(processor));
        } else {
            label("MODEL", cap(model));
            label("REASONING", cap(effort));
            label("MIX INSTRUCTIONS", cap(instructions));
           #if JUCE_MAC
            const auto shortcut = "COMMAND-RETURN TO RUN";
           #else
            const auto shortcut = "CTRL-RETURN TO RUN";
           #endif
            draw(g, shortcut,
                 {28, run.getY(), 280, run.getHeight()}, 13, sage);
        }
        g.setColour(sage.withAlpha(.33f));
        g.fillRoundedRectangle(divider.withSizeKeepingCentre(42, 3).toFloat(), 1.5f);
        label("SESSION   /   REPORT", {28, scan.getY(), 250, scan.getHeight()});
        draw(g, status, {28, getHeight()-31, getWidth()-56, 23}, 14, sage);
    }

    void resized() override {
        auto area = getLocalBounds().reduced(28, 0);
        area.removeFromTop(84);
        area.removeFromBottom(38);
        auto tabs = area.removeFromTop(34);
        assistant.setBounds(tabs.removeFromLeft(135));
        tabs.removeFromLeft(8);
        referenceTab.setBounds(tabs.removeFromLeft(135));
        area.removeFromTop(16);
        workspace = area;
        auto work = area.removeFromTop(jlimit(255, jmax(255, area.getHeight()-175),
                                              roundToInt(area.getHeight()*workShare)));
        if (referenceMode) {
            work.removeFromTop(23);
            auto library = work.removeFromTop(34);
            refresh.setBounds(library.removeFromRight(160));
            library.removeFromRight(10);
            reference.setBounds(library);
            work.removeFromTop(18);
            auto cards = work.removeFromTop(jmin(170, work.getHeight()));
            capturePanel = cards.removeFromLeft((cards.getWidth()-14)/2);
            cards.removeFromLeft(14);
            matchPanel = cards;
            auto left = capturePanel.reduced(12);
            auto right = matchPanel.reduced(12);
            left.removeFromTop(21);
            right.removeFromTop(21);
            source.setBounds(left.removeFromTop(30));
            target.setBounds(right.removeFromTop(30));
            right.removeFromTop(20);
            processor.setBounds(right.removeFromTop(30));
            capture.setBounds(left.removeFromBottom(32));
            match.setBounds(right.removeFromBottom(32));
        } else {
            work.removeFromTop(22);
            auto fields = work.removeFromTop(34);
            effort.setBounds(fields.removeFromRight(170));
            fields.removeFromRight(14);
            model.setBounds(fields);
            work.removeFromTop(29);
            auto footer = work.removeFromBottom(36);
            run.setBounds(footer.removeFromRight(174));
            work.removeFromBottom(8);
            instructions.setBounds(work);
        }
        divider = area.removeFromTop(14);
        auto actions = area.removeFromTop(34);
        rollback.setBounds(actions.removeFromRight(150));
        actions.removeFromRight(8);
        analyse.setBounds(actions.removeFromRight(125));
        actions.removeFromRight(8);
        scan.setBounds(actions.removeFromRight(110));
        area.removeFromTop(8);
        report.setBounds(area);
    }

    void mouseMove(const MouseEvent& e) override {
        setMouseCursor(divider.contains(e.getPosition()) ? MouseCursor::UpDownResizeCursor : MouseCursor::NormalCursor);
    }
    void mouseDown(const MouseEvent& e) override { draggingDivider = divider.contains(e.getPosition()); }
    void mouseDrag(const MouseEvent& e) override {
        if (!draggingDivider || workspace.isEmpty()) return;
        workShare = jlimit(.0f, 1.f, static_cast<float>(e.y-workspace.getY())/workspace.getHeight());
        resized();
        repaint();
    }

private:
    static Rectangle<int> cap(const Component& c) {
        return {c.getX(), c.getY()-21, c.getWidth(), 19};
    }
    static void draw(Graphics& g, const String& text, Rectangle<int> bounds, float size, Colour colour,
                     Justification align = Justification::centredLeft) {
        g.setFont(FontOptions(size, Font::bold));
        g.setColour(colour);
        g.drawFittedText(text, bounds, align, 1);
    }
    static void face(TextButton& button, bool primary) {
        button.setColour(TextButton::buttonColourId, primary ? gold : control);
        button.setColour(TextButton::textColourOffId, primary ? ink : cream);
    }
    void showReference(bool show) {
        referenceMode = show;
        for (auto* item : std::initializer_list<Component*>{&reference,&refresh,&source,&target,&processor,&capture,&match})
            item->setVisible(show);
        for (auto* item : std::initializer_list<Component*>{&model,&effort,&instructions,&run})
            item->setVisible(!show);
        face(assistant, !show);
        face(referenceTab, show);
        for (auto* button : {&run,&match}) face(*button, true);
        for (auto* button : {&capture,&refresh,&scan,&analyse,&rollback}) face(*button, false);
        resized();
        repaint();
    }

    void ask() {
        auto text = instructions.getText().trim();
        if (text.isEmpty()) { notice("Enter mix instructions first."); return; }
        auto modelId = model.getText().trim();
        auto level = efforts[jmax(0, effort.getSelectedId()-1)];
        settings.setValue("model", modelId);
        settings.setValue("effort", level);
        request("ask", {{"prompt", text}, {"model", modelId}, {"effort", level}});
    }
    void referenceAction(const String& action) {
        const auto trackNumber = (action == "capture_reference" ? source : target).getText().getIntValue();
        request(action, {{"reference", reference.getText()}, {"track", trackNumber}, {"processor", processor.getText()}});
    }
    void request(const String& action, std::initializer_list<std::pair<Identifier, var>> fields = {}) {
        if (busy) return;
        auto python = companion.getChildFile("venv/bin/python");
        auto script = companion.getChildFile("assist.py");
        if (!python.existsAsFile() || !script.existsAsFile()) {
            notice("Companion missing. Run the standalone installer.");
            return;
        }
        var body(new DynamicObject());
        body.getDynamicObject()->setProperty("action", action);
        for (const auto& [key, value] : fields) body.getDynamicObject()->setProperty(key, value);
        exchange = std::make_unique<TemporaryFile>(companion.getChildFile("desktop-request.json"));
        if (!exchange->getFile().replaceWithText(JSON::toString(body)) ||
            !child.start(StringArray{python.getFullPathName(), script.getFullPathName(), exchange->getFile().getFullPathName()}, 0)) {
            exchange.reset();
            notice("Could not start the companion.");
            return;
        }
        busy = true;
        for (auto* button : {&run,&capture,&match,&refresh,&scan,&analyse,&rollback}) button->setEnabled(false);
        notice(action.replaceCharacter('_', ' ').toUpperCase() + "...");
        startTimer(70);
    }
    void timerCallback() override {
        if (child.isRunning()) return;
        stopTimer();
        auto reply = JSON::parse(exchange->getFile());
        exchange.reset();
        busy = false;
        for (auto* button : {&run,&capture,&match,&refresh,&scan,&analyse,&rollback}) button->setEnabled(true);
        auto refs = reply.getProperty("references", {});
        if (auto* names = refs.getArray()) {
            auto selected = reference.getText();
            reference.clear(dontSendNotification);
            for (auto& name : *names) reference.addItem(name.toString(), reference.getNumItems()+1);
            reference.setText(selected, dontSendNotification);
            notice(String(names->size()) + " saved references");
            return;
        }
        auto error = reply.getProperty("error", {}).toString();
        auto message = error.isNotEmpty() ? error : reply.getProperty("text", {}).toString();
        report.moveCaretToEnd();
        report.insertTextAtCaret((report.isEmpty() ? String() : "\n\n") +
            (message.isEmpty() ? "The companion exited without a result." : message));
        notice(error.isNotEmpty() || message.isEmpty() ? "Request failed" : "Ready");
        if (reply.getProperty("status", {}).toString() == "SAVED") request("list_references");
    }

    ConsoleStyle style;
    PropertiesFile& settings;
    const File companion = File::getSpecialLocation(File::userHomeDirectory)
        .getChildFile("Library/Application Support/YodoMixAssist");
    const StringArray efforts{"", "low", "medium", "high", "xhigh"};
    const StringArray effortNames{"Default", "Low", "Medium", "High", "Extra High"};
    Instructions instructions;
    TextEditor report, source, target, processor;
    ComboBox model, effort, reference;
    TextButton assistant{"Assistant"}, referenceTab{"Reference EQ"}, run{"Run assistant"}, capture{"Capture reference"},
        match{"Match reference"}, refresh{"Refresh references"}, scan{"Scan REAPER"},
        analyse{"Analyse tracks"}, rollback{"Roll back last edit"};
    ChildProcess child;
    std::unique_ptr<TemporaryFile> exchange;
    Rectangle<int> capturePanel, matchPanel, divider, workspace;
    float workShare = .53f;
    bool draggingDivider = false;
    String status{"Ready"};
    bool busy = false, referenceMode = false;
};

class Window final : public DocumentWindow {
public:
    explicit Window(PropertiesFile& settings)
        : DocumentWindow("YodoMixAssist", ink, DocumentWindow::allButtons) {
        setUsingNativeTitleBar(true);
        setContentOwned(new Console(settings), false);
        setResizable(true, true);
        setResizeLimits(720, 690, 2400, 1800);
        centreWithSize(1040, 820);
        setVisible(true);
    }
    void closeButtonPressed() override {
        auto& console = *static_cast<Console*>(getContentComponent());
        if (console.isBusy()) console.notice("Wait for the current request to finish before closing.");
        else JUCEApplication::getInstance()->systemRequestedQuit();
    }
};

class DesktopApp final : public JUCEApplication {
public:
    const String getApplicationName() override { return "YodoMixAssist"; }
    const String getApplicationVersion() override { return "0.3.0"; }
    bool moreThanOneInstanceAllowed() override { return false; }
    void initialise(const String&) override {
        PropertiesFile::Options options;
        options.applicationName = "YodoMixAssistDesktop";
        options.filenameSuffix = "settings";
        options.osxLibrarySubFolder = "Application Support";
        settings.setStorageParameters(options);
        window = std::make_unique<Window>(*settings.getUserSettings());
    }
    void systemRequestedQuit() override {
        auto& console = *static_cast<Console*>(window->getContentComponent());
        if (console.isBusy()) console.notice("Wait for the current request to finish before closing.");
        else quit();
    }
    void shutdown() override { window.reset(); }
private:
    ApplicationProperties settings;
    std::unique_ptr<Window> window;
};
}
START_JUCE_APPLICATION(DesktopApp)
