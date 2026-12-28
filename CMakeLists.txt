cmake_minimum_required(VERSION 3.22)
# Release support: Apple Silicon (M2 and later), macOS 11+.
if(CMAKE_HOST_APPLE)
  if(NOT DEFINED CMAKE_OSX_ARCHITECTURES)
    set(CMAKE_OSX_ARCHITECTURES arm64 CACHE STRING "Supported Mac architecture")
  endif()
  if(NOT CMAKE_OSX_ARCHITECTURES STREQUAL "arm64")
    message(FATAL_ERROR "YodoMixAssist supports native Apple Silicon arm64 builds only")
  endif()
  set(CMAKE_OSX_DEPLOYMENT_TARGET 11.0 CACHE STRING "Minimum macOS version")
endif()
project(YodoMixAssist VERSION 0.3.0 LANGUAGES C CXX)
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
include(CTest)
include(FetchContent)
set(JUCE_PATH "" CACHE PATH "Optional existing JUCE 8.0.12 checkout")
if(JUCE_PATH)
  add_subdirectory("${JUCE_PATH}" "${CMAKE_BINARY_DIR}/JUCE")
else()
  FetchContent_Declare(JUCE GIT_REPOSITORY https://github.com/juce-framework/JUCE.git
    GIT_TAG 29396c22c93392d6738e021b83196283d6e4d850 GIT_SHALLOW FALSE)
  FetchContent_MakeAvailable(JUCE)
endif()
juce_add_plugin(YodoMixAssist
  COMPANY_NAME "Doornenbal Audio"
  BUNDLE_ID "nl.doornenbal.yodomixassist"
  PLUGIN_MANUFACTURER_CODE Jdau
  PLUGIN_CODE Yma1
  FORMATS VST3
  PRODUCT_NAME "YodoMixAssist"
  IS_SYNTH FALSE NEEDS_MIDI_INPUT FALSE NEEDS_MIDI_OUTPUT FALSE
  IS_MIDI_EFFECT FALSE EDITOR_WANTS_KEYBOARD_FOCUS TRUE
  COPY_PLUGIN_AFTER_BUILD FALSE VST3_CATEGORIES Fx)
juce_generate_juce_header(YodoMixAssist)
target_sources(YodoMixAssist PRIVATE Source/Plugin.cpp)
target_compile_definitions(YodoMixAssist PUBLIC
  JUCE_WEB_BROWSER=0 JUCE_USE_CURL=0 JUCE_VST3_CAN_REPLACE_VST2=0
  JUCE_DISPLAY_SPLASH_SCREEN=0)
target_link_libraries(YodoMixAssist PRIVATE juce::juce_audio_utils juce::juce_dsp
  PUBLIC juce::juce_recommended_config_flags juce::juce_recommended_warning_flags)

if(BUILD_TESTING)
  add_executable(MixChecks tests/Checks.cpp)
  target_include_directories(MixChecks PRIVATE "${JUCE_MODULES_DIR}")
  target_compile_definitions(MixChecks PRIVATE JUCE_GLOBAL_MODULE_SETTINGS_INCLUDED=1)
  target_link_libraries(MixChecks PRIVATE YodoMixAssist)
  add_test(NAME controls_state_audio COMMAND MixChecks)
endif()

# Separate process. No third-party code runs in the mix assistant's audio callback.
option(BUILD_METER_PROBE "Build offline VST3 meter host" ON)
if(BUILD_METER_PROBE)
  set(pink_header "${CMAKE_BINARY_DIR}/pink/MeterDSP.h")
  file(DOWNLOAD
    https://raw.githubusercontent.com/johandoornenbal/YodoPinkMeter/bb4d573da34486693176a9608415e407470cb99f/Source/MeterDSP.h
    "${pink_header}" TLS_VERIFY ON
    EXPECTED_HASH SHA256=5acc4adbf0b18dc84ba1e4e1ea25ba4f8b67d840924077dc1ad5ecec26b8e749)
  juce_add_console_app(MeterProbe PRODUCT_NAME MeterProbe PLUGINHOST_AU "${APPLE}")
  target_sources(MeterProbe PRIVATE Source/MeterProbe.cpp)
  target_include_directories(MeterProbe PRIVATE "${CMAKE_BINARY_DIR}/pink")
  target_compile_definitions(MeterProbe PRIVATE JUCE_WEB_BROWSER=0 JUCE_USE_CURL=0
    JUCE_PLUGINHOST_VST3=1 JUCE_MODAL_LOOPS_PERMITTED=1)
  target_link_libraries(MeterProbe PRIVATE juce::juce_audio_processors juce::juce_audio_formats)
endif()

juce_add_gui_app(YodoMixAssistDesktop
  PRODUCT_NAME "YodoMixAssist"
  COMPANY_NAME "Doornenbal Audio"
  BUNDLE_ID "nl.doornenbal.audio.YodoMixAssistDesktop")
target_sources(YodoMixAssistDesktop PRIVATE Source/Desktop.cpp)
target_compile_definitions(YodoMixAssistDesktop PRIVATE JUCE_WEB_BROWSER=0 JUCE_USE_CURL=0)
target_link_libraries(YodoMixAssistDesktop PRIVATE juce::juce_gui_basics)
