#include <iostream>
#include <juce_audio_utils/juce_audio_utils.h>
using namespace juce;
template<typename T> bool transparent(AudioProcessor& p) {
    p.setProcessingPrecision(sizeof(T)==8 ? AudioProcessor::doublePrecision : AudioProcessor::singlePrecision);
    p.setRateAndBufferSizeDetails(48000,512);
    p.prepareToPlay(48000,512);
    AudioBuffer<T> b(2,512), original;
    MidiBuffer midi;
    for(int c=0;c<2;++c)
        for(int i=0;i<512;++i)
            b.setSample(c,i,T((c==0?.23:.15)*std::sin(.1*i)));
    original.makeCopyOf(b);
    p.processBlock(b,midi);
    p.releaseResources();
    for(int c=0;c<2;++c)
        if(std::memcmp(b.getReadPointer(c),original.getReadPointer(c),512*sizeof(T))) return false;
    return true;
}
int main(int argc,char** argv) {
    ScopedJuceInitialiser_GUI gui;
    std::unique_ptr<AudioProcessor> p(createPluginFilter());
    if(!transparent<float>(*p) || !transparent<double>(*p)) return 1;
    std::unique_ptr<AudioProcessorEditor> ui(p->createEditor());
    if (!ui || p->getLatencySamples()!=0) return 2;
    for(auto* c:ui->getChildren()) {
        if(auto* edit=dynamic_cast<TextEditor*>(c); edit && !edit->isReadOnly()) {
            edit->keyPressed(KeyPress(KeyPress::returnKey,ModifierKeys::shiftModifier,0));
            if(edit->getText()!="\n") return 7;
            edit->clear();
        }
    }
    if(argc>1) {
        TextEditor* prompt=nullptr;
        TextButton* preview=nullptr;
        TextButton* apply=nullptr;
        for(auto* c:ui->getChildren()) {
            if(auto* btn=dynamic_cast<TextButton*>(c)) {
                if(btn->getButtonText()=="Preview with Codex") preview=btn;
                if(btn->getButtonText()=="Apply changes") apply=btn;
            }
            if(auto* edit=dynamic_cast<TextEditor*>(c); edit && !edit->isReadOnly())
                { prompt=edit; edit->setText("Can you please balance the tracks?"); }
        }
        if(argc>2 && String(argv[2])=="--fixture") {
            if(!preview || !apply || apply->isEnabled()) return 4;
            if(!prompt || !prompt->keyPressed(KeyPress(KeyPress::returnKey))) return 6;
            for(int n=0;n<200 && !apply->isEnabled();++n) {
                Thread::sleep(50);
                Timer::callPendingTimersSynchronously();
            }
            if(!apply->isEnabled()) {
                for(auto* c:ui->getChildren())
                    if(auto* t=dynamic_cast<TextEditor*>(c)) std::cerr<<t->getText()<<std::endl;
                return 5;
            }
        }
        Thread::sleep(55);
        Timer::callPendingTimersSynchronously();
        auto image=ui->createComponentSnapshot(ui->getLocalBounds());
        FileOutputStream out(File::getCurrentWorkingDirectory().getChildFile(argv[1]));
        out.setPosition(0); out.truncate();
        if(!PNGImageFormat().writeImageToStream(image,out)) return 3;
    }
    return 0;
}
