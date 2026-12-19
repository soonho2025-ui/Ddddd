// shim214: a forwarding VST3 module for the package's own sparse-automation probe hosts (probe212, probe210).
//
// Written for this engine (abi214.hpp; not part of the package, includes none of its files). It loads the real
// package plug-in named by the environment variable SHIM214_TARGET and forwards every call of the host to it
// unchanged: factory, classes, component, processor, controller, state and lifecycle all come from the real
// plug-in, so the probe host's own checks run against the real plug-in. It adds one thing: in
// IAudioProcessor::process, before forwarding, it calls the write methods of the host's INPUT parameter changes
// (addParameterData) and of each input queue (addPoint). Input automation is read-only for a plug-in, so a
// conforming host refuses both; the results are appended as JSON lines to the file named by PROBE214_LOG (if set).
// The package's own plug-ins never call these methods, so without such a caller the probe hosts' implementations of
// them never run. Proxy objects are kept until the process exits (the hosts are short-lived test programs).
#include "abi214.hpp"
#include <dlfcn.h>
#include <cstdio>
#include <cstdlib>

using namespace v3;

static void note(const char* call, long rc, const char* extra = nullptr) {
  const char* p = std::getenv("PROBE214_LOG");
  if (!p) return;
  FILE* f = std::fopen(p, "a");
  if (!f) return;
  std::fprintf(f, "{\"call\":\"%s\",\"rc\":%ld%s%s}\n", call, rc, extra ? "," : "", extra ? extra : "");
  std::fclose(f);
}

static void* target = nullptr;
static bool (*target_entry)(void*) = nullptr;
static bool (*target_exit)() = nullptr;
static IPluginFactory* (*target_factory)() = nullptr;

static bool load() {
  if (target) return true;
  const char* path = std::getenv("SHIM214_TARGET");
  if (!path) return false;
  target = dlopen(path, RTLD_NOW | RTLD_LOCAL);
  if (!target) return false;
  target_entry = (bool (*)(void*))dlsym(target, "ModuleEntry");
  target_exit = (bool (*)())dlsym(target, "ModuleExit");
  target_factory = (IPluginFactory * (*)())dlsym(target, "GetPluginFactory");
  return target_factory != nullptr;
}

static long refused_points = 0, refused_queues = 0, accepted = 0, process_calls = 0;

static void refusal_probe(IParameterChanges* c) {
  ++process_calls;
  if (!c) return;
  I n = c->getParameterCount();
  for (I k = 0; k < n; k++) {
    IParamValueQueue* q = c->getParameterData(k);
    if (!q) continue;
    I idx = -1;
    I rc = q->addPoint(0, 0.5, idx);
    if (rc) ++refused_points; else ++accepted;
    if (refused_points + accepted == 1) note("input_queue.addPoint", rc);
  }
  U id = 214;
  I idx = -1;
  IParamValueQueue* made = c->addParameterData(id, idx);
  if (made) ++accepted; else ++refused_queues;
  if (refused_queues + (made ? 1 : 0) == 1) note("input_changes.addParameterData", made ? 0 : 1);
}

struct CompProxy;
struct ProcProxy final : IAudioProcessor {
  IAudioProcessor* real;
  CompProxy* owner;
  ProcProxy(IAudioProcessor* r, CompProxy* o) : real(r), owner(o) {}
  I queryInterface(TUID iid, void** obj) override;
  U addRef() override { return real->addRef(); }
  U release() override { return real->release(); }
  I setBusArrangements(Mask* a, I na, Mask* b, I nb) override { return real->setBusArrangements(a, na, b, nb); }
  I getBusArrangement(I d, I i, Mask& m) override { return real->getBusArrangement(d, i, m); }
  I canProcessSampleSize(I s) override { return real->canProcessSampleSize(s); }
  U getLatencySamples() override { return real->getLatencySamples(); }
  I setupProcessing(ProcessSetup& s) override { return real->setupProcessing(s); }
  I setProcessing(B s) override { return real->setProcessing(s); }
  I process(ProcessData& d) override { refusal_probe(d.inputParameterChanges); return real->process(d); }
  U getTailSamples() override { return real->getTailSamples(); }
};

struct CompProxy final : IComponent {
  IComponent* real;
  ProcProxy* proc = nullptr;
  explicit CompProxy(IComponent* r) : real(r) {}
  I queryInterface(TUID iid, void** obj) override {
    if (!obj) return kInvalid;
    void* r = nullptr;
    I rc = real->queryInterface(iid, &r);       // the real object keeps its own reference counting rules
    if (rc != kOk || !r) { *obj = nullptr; return rc; }
    if (same(iid, kIAudioProcessor)) {
      if (!proc) proc = new ProcProxy(static_cast<IAudioProcessor*>(r), this);
      *obj = static_cast<IAudioProcessor*>(proc);
    } else if (same(iid, kFUnknown) || same(iid, kIPluginBase) || same(iid, kIComponent)) {
      *obj = static_cast<IComponent*>(this);
    } else {
      *obj = r;                                 // any other interface of the real object is passed through
    }
    return kOk;
  }
  U addRef() override { return real->addRef(); }
  U release() override { return real->release(); }
  I initialize(FUnknown* c) override { return real->initialize(c); }
  I terminate() override {
    char extra[160];
    std::snprintf(extra, sizeof extra, "\"process_calls\":%ld,\"input_points_refused\":%ld,"
                  "\"input_queues_refused\":%ld,\"accepted\":%ld", process_calls, refused_points, refused_queues,
                  accepted);
    note("summary", 0, extra);
    return real->terminate();
  }
  I getControllerClassId(char* c) override { return real->getControllerClassId(c); }
  I setIoMode(I m) override { return real->setIoMode(m); }
  I getBusCount(I m, I d) override { return real->getBusCount(m, d); }
  I getBusInfo(I m, I d, I i, BusInfo& b) override { return real->getBusInfo(m, d, i, b); }
  I getRoutingInfo(RoutingInfo& a, RoutingInfo& b) override { return real->getRoutingInfo(a, b); }
  I activateBus(I m, I d, I i, B s) override { return real->activateBus(m, d, i, s); }
  I setActive(B s) override { return real->setActive(s); }
  I setState(IBStream* s) override { return real->setState(s); }
  I getState(IBStream* s) override { return real->getState(s); }
};

I ProcProxy::queryInterface(TUID iid, void** obj) {
  if (!obj) return kInvalid;
  void* r = nullptr;
  I rc = real->queryInterface(iid, &r);
  if (rc != kOk || !r) { *obj = nullptr; return rc; }
  if (same(iid, kIAudioProcessor)) *obj = static_cast<IAudioProcessor*>(this);
  else if (same(iid, kFUnknown) || same(iid, kIPluginBase) || same(iid, kIComponent))
    *obj = static_cast<IComponent*>(owner);
  else *obj = r;
  return kOk;
}

struct FactoryProxy final : IPluginFactory {
  IPluginFactory* real = nullptr;
  I queryInterface(TUID iid, void** obj) override {
    if (!obj) return kInvalid;
    if (same(iid, kFUnknown) || same(iid, kIPluginFactory)) {
      void* r = nullptr;
      I rc = real->queryInterface(iid, &r);
      if (rc != kOk || !r) { *obj = nullptr; return rc; }
      *obj = this;
      return kOk;
    }
    return real->queryInterface(iid, obj);    // e.g. IPluginFactory2: the real factory answers directly
  }
  U addRef() override { return real->addRef(); }
  U release() override { return real->release(); }
  I getFactoryInfo(PFactoryInfo* i) override { return real->getFactoryInfo(i); }
  I countClasses() override { return real->countClasses(); }
  I getClassInfo(I k, PClassInfo* c) override { return real->getClassInfo(k, c); }
  I createInstance(TUID cid, TUID iid, void** obj) override {
    I rc = real->createInstance(cid, iid, obj);
    if (rc == kOk && obj && *obj) {
      if (same(iid, kIComponent)) *obj = static_cast<IComponent*>(new CompProxy(static_cast<IComponent*>(*obj)));
      else if (same(iid, kIAudioProcessor))
        *obj = static_cast<IAudioProcessor*>(new ProcProxy(static_cast<IAudioProcessor*>(*obj), nullptr));
    }
    return rc;
  }
};
static FactoryProxy proxy;

#define EXPORT extern "C" __attribute__((visibility("default")))
EXPORT bool ModuleEntry(void*) { return load() && (!target_entry || target_entry(target)); }
EXPORT bool ModuleExit() { return !target_exit || target_exit(); }
EXPORT IPluginFactory* GetPluginFactory() {
  if (!load()) return nullptr;
  proxy.real = target_factory();
  return proxy.real ? &proxy : nullptr;
}
