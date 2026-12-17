// abi214.hpp: the parts of the public VST3 binary interface that host214, probe214 and shim214 use (214 phase 4).
//
// Written for this engine from the published VST3 interface definitions (vtable order, structure layout and
// interface identifiers in the non-COM byte order used on Linux). It includes nothing from the legacy package.
#pragma once
#include <cstddef>
#include <cstdint>
#include <cstring>

namespace v3 {
using I = int32_t; using U = uint32_t; using B = uint8_t; using Mask = uint64_t; using Wide = int64_t;
using TUID = const char*;

// result codes (non-COM platforms)
constexpr I kOk = 0, kFalse = 1, kInvalid = 2, kNotImplemented = 3, kNoInterface = -1;

// interface identifiers
static const char kFUnknown[] = "\x00\x00\x00\x00\x00\x00\x00\x00\xc0\x00\x00\x00\x00\x00\x00\x46";
static const char kIPluginBase[] = "\x22\x88\x8d\xdb\x15\x6e\x45\xae\x83\x58\xb3\x48\x08\x19\x06\x25";
static const char kIPluginFactory[] = "\x7a\x4d\x81\x1c\x52\x11\x4a\x1f\xae\xd9\xd2\xee\x0b\x43\xbf\x9f";
static const char kIPluginFactory2[] = "\x00\x07\xb6\x50\xf2\x4b\x4c\x0b\xa4\x64\xed\xb9\xf0\x0b\x2a\xbb";
static const char kIComponent[] = "\xe8\x31\xff\x31\xf2\xd5\x43\x01\x92\x8e\xbb\xee\x25\x69\x78\x02";
static const char kIAudioProcessor[] = "\x42\x04\x3f\x99\xb7\xda\x45\x3c\xa5\x69\xe7\x9d\x9a\xae\xc3\x3d";
static const char kIEditController[] = "\xdc\xd7\xbb\xe3\x77\x42\x44\x8d\xa8\x74\xaa\xcc\x97\x9c\x75\x9e";
static const char kIComponentHandler[] = "\x93\xa0\xbe\xa3\x0b\xd0\x45\xdb\x8e\x89\x0b\x0c\xc1\xe4\x6a\xc6";
static const char kIHostApplication[] = "\x58\xe5\x95\xcc\xdb\x2d\x49\x69\x8b\x6a\xaf\x8c\x36\xa6\x64\xe5";
static const char kIBStream[] = "\xc3\xbf\x6e\xa2\x30\x99\x47\x52\x9b\x6b\xf9\x90\x1e\xe3\x3e\x9b";
static const char kIParamValueQueue[] = "\x01\x26\x3a\x18\xed\x07\x4f\x6f\x98\xc9\xd3\x56\x46\x86\xf9\xba";
static const char kIParameterChanges[] = "\xa4\x77\x96\x63\x0b\xb6\x4a\x56\xb4\x43\x84\xa8\x46\x6f\xeb\x9d";
inline bool same(TUID a, TUID b) { return a && b && !std::memcmp(a, b, 16); }

struct FUnknown { virtual I queryInterface(TUID, void**) = 0; virtual U addRef() = 0; virtual U release() = 0; };
struct IPluginBase : FUnknown { virtual I initialize(FUnknown*) = 0; virtual I terminate() = 0; };

struct PFactoryInfo { char vendor[64], url[256], email[128]; I flags; };
struct PClassInfo { char cid[16]; I cardinality; char category[32], name[64]; };
struct IPluginFactory : FUnknown {
  virtual I getFactoryInfo(PFactoryInfo*) = 0; virtual I countClasses() = 0;
  virtual I getClassInfo(I, PClassInfo*) = 0; virtual I createInstance(TUID, TUID, void**) = 0;
};

struct BusInfo { I mediaType, direction, channelCount; char16_t name[128]; I busType; U flags; };
struct RoutingInfo { I mediaType, busIndex, channel; };
struct IBStream : FUnknown {
  virtual I read(void*, I, I*) = 0; virtual I write(void*, I, I*) = 0;
  virtual I seek(Wide, I, Wide*) = 0; virtual I tell(Wide*) = 0;
};
struct IComponent : IPluginBase {
  virtual I getControllerClassId(char*) = 0; virtual I setIoMode(I) = 0;
  virtual I getBusCount(I, I) = 0; virtual I getBusInfo(I, I, I, BusInfo&) = 0;
  virtual I getRoutingInfo(RoutingInfo&, RoutingInfo&) = 0; virtual I activateBus(I, I, I, B) = 0;
  virtual I setActive(B) = 0; virtual I setState(IBStream*) = 0; virtual I getState(IBStream*) = 0;
};

struct IParamValueQueue : FUnknown {
  virtual U getParameterId() = 0; virtual I getPointCount() = 0;
  virtual I getPoint(I, I&, double&) = 0; virtual I addPoint(I, double, I&) = 0;
};
struct IParameterChanges : FUnknown {
  virtual I getParameterCount() = 0; virtual IParamValueQueue* getParameterData(I) = 0;
  virtual IParamValueQueue* addParameterData(const U&, I&) = 0;
};
struct ProcessSetup { I processMode, symbolicSampleSize, maxSamplesPerBlock; double sampleRate; };
struct AudioBusBuffers { I numChannels; Mask silenceFlags; float** channelBuffers32; };
struct ProcessData {
  I processMode, symbolicSampleSize, numSamples, numInputs, numOutputs;
  AudioBusBuffers *inputs, *outputs;
  IParameterChanges *inputParameterChanges, *outputParameterChanges;
  FUnknown *inputEvents, *outputEvents;
  void* processContext;
};
struct IAudioProcessor : FUnknown {
  virtual I setBusArrangements(Mask*, I, Mask*, I) = 0; virtual I getBusArrangement(I, I, Mask&) = 0;
  virtual I canProcessSampleSize(I) = 0; virtual U getLatencySamples() = 0;
  virtual I setupProcessing(ProcessSetup&) = 0; virtual I setProcessing(B) = 0;
  virtual I process(ProcessData&) = 0; virtual U getTailSamples() = 0;
};

struct ParameterInfo {
  U id; char16_t title[128], shortTitle[128], units[128]; I stepCount; double defaultNormalizedValue; I unitId, flags;
};
struct IComponentHandler : FUnknown {
  virtual I beginEdit(U) = 0; virtual I performEdit(U, double) = 0; virtual I endEdit(U) = 0;
  virtual I restartComponent(I) = 0;
};
struct IEditController : IPluginBase {
  virtual I setComponentState(IBStream*) = 0; virtual I setState(IBStream*) = 0; virtual I getState(IBStream*) = 0;
  virtual I getParameterCount() = 0; virtual I getParameterInfo(I, ParameterInfo&) = 0;
  virtual I getParamStringByValue(U, double, char16_t*) = 0; virtual I getParamValueByString(U, char16_t*, double&) = 0;
  virtual double normalizedParamToPlain(U, double) = 0; virtual double plainParamToNormalized(U, double) = 0;
  virtual double getParamNormalized(U) = 0; virtual I setParamNormalized(U, double) = 0;
  virtual I setComponentHandler(IComponentHandler*) = 0; virtual void* createView(const char*) = 0;
};
// IHostApplication methods after FUnknown
struct IHostApplication : FUnknown {
  virtual I getName(char16_t*) = 0; virtual I createInstance(TUID, TUID, void**) = 0;
};

static_assert(sizeof(ProcessSetup) == 24 && sizeof(AudioBusBuffers) == 24 && sizeof(ProcessData) == 80 &&
              sizeof(BusInfo) == 276 && sizeof(PClassInfo) == 116 && sizeof(PFactoryInfo) == 452 &&
              offsetof(ParameterInfo, stepCount) == 772 && offsetof(ParameterInfo, defaultNormalizedValue) == 776 &&
              sizeof(ParameterInfo) == 792, "VST3 binary layout");
}  // namespace v3
