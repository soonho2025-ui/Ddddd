// host214: a conformance-style VST3 host for the legacy package's own Linux plug-ins (214 phase 4).
//
// Written for this engine from the public VST3 binary interface (abi214.hpp; it is not part of the package and
// includes none of its files). It loads one module, calls every method of IPluginFactory, IComponent,
// IAudioProcessor and IEditController in the order the VST3 specification gives a host (factory info, classes,
// instance, initialize, controller class and controller instance with its parameters, value conversions, component
// handler and state synchronisation, I/O mode, buses, routing, bus activation, arrangements, sample sizes, latency,
// setup, activation, processing, tail, state round trip through a memory IBStream, terminate, release), processes a
// stereo signal block by block and prints one JSON line per call with the plug-in's result code. Nothing a call
// returns is interpreted beyond what the next call needs.
//
// usage: host214 MODULE.so [--in IN.f32] [--out OUT.f32] [--frames N] [--block N] [--rate R]
//                [--params ID,ID,...] [--value V]
//   IN.f32   interleaved stereo float32 frames (default: a deterministic -12 dBFS two-tone test signal of N frames)
//   --params parameter ids sent as one automation point per sample (the way the package's own hosts send them)
#include "abi214.hpp"
#include <dlfcn.h>
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <string>
#include <vector>

using namespace v3;

static void out(const char* call, long rc, const char* extra = nullptr) {
  std::printf("{\"call\":\"%s\",\"rc\":%ld%s%s}\n", call, rc, extra ? "," : "", extra ? extra : "");
  std::fflush(stdout);
}

// ---------------------------------------------------------------- host-side objects
struct HostApp final : IHostApplication {
  I getName(char16_t* name) override {           // String128
    const char16_t n[] = u"host214";
    std::memcpy(name, n, sizeof(n));
    return kOk;
  }
  I createInstance(TUID, TUID, void** obj) override { if (obj) *obj = nullptr; return kNoInterface; }
  I queryInterface(TUID iid, void** obj) override {
    if (!obj) return kInvalid;
    *obj = (same(iid, kFUnknown) || same(iid, kIHostApplication)) ? this : nullptr;
    return *obj ? kOk : kNoInterface;
  }
  U addRef() override { return 1; }
  U release() override { return 1; }
};

struct Handler final : IComponentHandler {       // the controller's edits reach the host here
  long edits = 0;
  I beginEdit(U) override { return kOk; }
  I performEdit(U, double) override { ++edits; return kOk; }
  I endEdit(U) override { return kOk; }
  I restartComponent(I) override { return kOk; }
  I queryInterface(TUID iid, void** obj) override {
    if (!obj) return kInvalid;
    *obj = (same(iid, kFUnknown) || same(iid, kIComponentHandler)) ? this : nullptr;
    return *obj ? kOk : kNoInterface;
  }
  U addRef() override { return 1; }
  U release() override { return 1; }
};

struct MemStream final : IBStream {
  std::vector<char> data; Wide pos = 0;
  I read(void* buf, I n, I* got) override {
    if (n < 0 || !buf) return kInvalid;
    Wide k = std::min<Wide>(n, (Wide)data.size() - pos);
    if (k < 0) k = 0;
    std::memcpy(buf, data.data() + pos, (size_t)k); pos += k;
    if (got) *got = (I)k;
    return kOk;
  }
  I write(void* buf, I n, I* put) override {
    if (n < 0 || !buf) return kInvalid;
    if ((Wide)data.size() < pos + n) data.resize((size_t)(pos + n));
    std::memcpy(data.data() + pos, buf, (size_t)n); pos += n;
    if (put) *put = n;
    return kOk;
  }
  I seek(Wide p, I mode, Wide* res) override {
    Wide base = mode == 0 ? 0 : mode == 1 ? pos : (Wide)data.size();
    if (base + p < 0) return kInvalid;
    pos = base + p; if (res) *res = pos;
    return kOk;
  }
  I tell(Wide* p) override { if (!p) return kInvalid; *p = pos; return kOk; }
  I queryInterface(TUID iid, void** obj) override {
    if (!obj) return kInvalid;
    *obj = (same(iid, kFUnknown) || same(iid, kIBStream)) ? this : nullptr;
    return *obj ? kOk : kNoInterface;
  }
  U addRef() override { return 1; }
  U release() override { return 1; }
};

struct Queue final : IParamValueQueue {
  U id = 0; std::vector<std::pair<I, double>> pts;
  U getParameterId() override { return id; }
  I getPointCount() override { return (I)pts.size(); }
  I getPoint(I i, I& off, double& v) override {
    if (i < 0 || i >= (I)pts.size()) return kInvalid;
    off = pts[i].first; v = pts[i].second; return kOk;
  }
  I addPoint(I off, double v, I& index) override { pts.push_back({off, v}); index = (I)pts.size() - 1; return kOk; }
  I queryInterface(TUID iid, void** obj) override {
    if (!obj) return kInvalid;
    *obj = (same(iid, kFUnknown) || same(iid, kIParamValueQueue)) ? this : nullptr;
    return *obj ? kOk : kNoInterface;
  }
  U addRef() override { return 1; }
  U release() override { return 1; }
};

struct Changes final : IParameterChanges {
  std::vector<Queue> q;
  Changes() { q.reserve(64); }                  // queue pointers handed out stay valid while queues are added
  I getParameterCount() override { return (I)q.size(); }
  IParamValueQueue* getParameterData(I i) override { return (i >= 0 && i < (I)q.size()) ? &q[i] : nullptr; }
  IParamValueQueue* addParameterData(const U& id, I& index) override {
    for (size_t i = 0; i < q.size(); i++) if (q[i].id == id) { index = (I)i; return &q[i]; }
    if (q.size() == q.capacity()) return nullptr;
    q.emplace_back(); q.back().id = id; index = (I)q.size() - 1; return &q.back();
  }
  I queryInterface(TUID iid, void** obj) override {
    if (!obj) return kInvalid;
    *obj = (same(iid, kFUnknown) || same(iid, kIParameterChanges)) ? this : nullptr;
    return *obj ? kOk : kNoInterface;
  }
  U addRef() override { return 1; }
  U release() override { return 1; }
};

static std::string ascii(const char16_t* s, size_t n) {
  std::string r;
  for (size_t i = 0; i < n && s[i]; i++) {
    char16_t c = s[i];
    r += (c >= 32 && c < 127 && c != '"' && c != '\\') ? (char)c : '?';
  }
  return r;
}

// the controller part of the sequence: parameters, value conversions, handler, state synchronisation
static void controller_step(IEditController* ctl, bool separate, IComponent* comp, HostApp& host, Handler& handler) {
  void* tmp = nullptr;
  out("controller.queryInterface(FUnknown)", ctl->queryInterface(kFUnknown, &tmp));
  if (tmp) static_cast<FUnknown*>(tmp)->release();
  tmp = nullptr;
  out("controller.queryInterface(IEditController)", ctl->queryInterface(kIEditController, &tmp));
  if (tmp) static_cast<FUnknown*>(tmp)->release();
  out("controller.addRef", ctl->addRef());
  out("controller.release", ctl->release());
  if (separate) out("controller.initialize", ctl->initialize(&host));
  I np = ctl->getParameterCount();
  out("controller.getParameterCount", np);
  for (I k = 0; k < np && k < 64; k++) {
    ParameterInfo pi{};
    I r = ctl->getParameterInfo(k, pi);
    char extra[400];
    if (r) { out("controller.getParameterInfo", r); continue; }
    double v = ctl->getParamNormalized(pi.id);
    char16_t text[128] = {};
    I sr = ctl->getParamStringByValue(pi.id, v, text);
    double back = -1;
    I br = sr ? kInvalid : ctl->getParamValueByString(pi.id, text, back);
    double plain = ctl->normalizedParamToPlain(pi.id, v);
    double norm = ctl->plainParamToNormalized(pi.id, plain);
    I setr = ctl->setParamNormalized(pi.id, v);
    std::snprintf(extra, sizeof extra,
                  "\"id\":%u,\"title\":\"%s\",\"steps\":%d,\"default\":%.17g,\"normalized\":%.17g,"
                  "\"text_rc\":%d,\"text\":\"%s\",\"parse_rc\":%d,\"parsed\":%.17g,\"plain\":%.17g,"
                  "\"plain_to_normalized\":%.17g,\"set_rc\":%d",
                  pi.id, ascii(pi.title, 128).c_str(), pi.stepCount, pi.defaultNormalizedValue, v, sr,
                  ascii(text, 128).c_str(), br, back, plain, norm, setr);
    out("controller.getParameterInfo", r, extra);
  }
  ParameterInfo bad{};
  out("controller.getParameterInfo(out of range)", ctl->getParameterInfo(np, bad));
  out("controller.setComponentHandler", ctl->setComponentHandler(&handler));
  MemStream cs;
  out("component.getState(for controller)", comp->getState(&cs));
  cs.seek(0, 0, nullptr);
  out("controller.setComponentState", ctl->setComponentState(&cs));
  MemStream es;
  out("controller.getState", ctl->getState(&es));
  es.seek(0, 0, nullptr);
  char extra[64];
  std::snprintf(extra, sizeof extra, "\"state_bytes\":%zu", es.data.size());
  out("controller.setState", ctl->setState(&es), extra);
  void* view = ctl->createView("editor");
  out("controller.createView(editor)", view ? 1 : 0);
  if (view) static_cast<FUnknown*>(view)->release();
}

// ---------------------------------------------------------------- the host sequence
int main(int argc, char** argv) {
  if (argc < 2) { std::fprintf(stderr, "usage: host214 MODULE.so [options]\n"); return 64; }
  const char *in_path = nullptr, *out_path = nullptr;
  long frames = 48000, block = 512; double rate = 48000, value = 0.5;
  std::vector<U> params;
  for (int i = 2; i + 1 < argc; i += 2) {
    std::string k = argv[i];
    if (k == "--in") in_path = argv[i + 1];
    else if (k == "--out") out_path = argv[i + 1];
    else if (k == "--frames") frames = std::atol(argv[i + 1]);
    else if (k == "--block") block = std::atol(argv[i + 1]);
    else if (k == "--rate") rate = std::atof(argv[i + 1]);
    else if (k == "--value") value = std::atof(argv[i + 1]);
    else if (k == "--params") {
      for (char* s = argv[i + 1]; *s;) { params.push_back((U)std::strtoul(s, &s, 10)); if (*s == ',') s++; }
    }
  }
  std::vector<float> x;
  if (in_path) {
    FILE* f = std::fopen(in_path, "rb");
    if (!f) { std::perror("input"); return 66; }
    float v;
    while (std::fread(&v, sizeof v, 1, f) == 1) x.push_back(v);
    std::fclose(f);
    frames = (long)(x.size() / 2);
  } else {
    x.resize((size_t)frames * 2);
    for (long n = 0; n < frames; n++) {
      double t = n / rate;
      x[2 * n] = (float)(0.25 * std::sin(2 * M_PI * 441.0 * t));
      x[2 * n + 1] = (float)(0.25 * std::sin(2 * M_PI * 1102.5 * t + 0.3));
    }
  }
  void* lib = dlopen(argv[1], RTLD_NOW | RTLD_LOCAL);
  if (!lib) { std::fprintf(stderr, "dlopen: %s\n", dlerror()); return 65; }
  auto entry = (bool (*)(void*))dlsym(lib, "ModuleEntry");
  auto leave = (bool (*)())dlsym(lib, "ModuleExit");
  auto get = (IPluginFactory * (*)())dlsym(lib, "GetPluginFactory");
  if (entry) out("ModuleEntry", entry(lib) ? 1 : 0);
  if (!get) { std::fprintf(stderr, "no GetPluginFactory\n"); return 65; }
  IPluginFactory* fac = get();
  if (!fac) return 65;
  void* tmp = nullptr;
  out("factory.queryInterface(FUnknown)", fac->queryInterface(kFUnknown, &tmp));
  if (tmp) static_cast<FUnknown*>(tmp)->release();
  tmp = nullptr;
  out("factory.queryInterface(IPluginFactory)", fac->queryInterface(kIPluginFactory, &tmp));
  if (tmp) static_cast<FUnknown*>(tmp)->release();
  tmp = nullptr;
  out("factory.queryInterface(IPluginFactory2)", fac->queryInterface(kIPluginFactory2, &tmp));
  if (tmp) static_cast<FUnknown*>(tmp)->release();
  out("factory.addRef", fac->addRef());
  out("factory.release", fac->release());
  PFactoryInfo fi{};
  out("getFactoryInfo", fac->getFactoryInfo(&fi));
  I nclass = fac->countClasses();
  out("countClasses", nclass);
  HostApp host;
  Handler handler;
  int processed = 0;
  for (I ci = 0; ci < nclass; ci++) {
    PClassInfo info{};
    I rc = fac->getClassInfo(ci, &info);
    out("getClassInfo", rc);
    if (rc || std::strncmp(info.category, "Audio Module Class", 32)) continue;
    void* obj = nullptr;
    out("createInstance(IComponent)", fac->createInstance(info.cid, kIComponent, &obj));
    if (!obj) continue;
    auto* comp = static_cast<IComponent*>(obj);
    void* pobj = nullptr;
    out("component.queryInterface(IAudioProcessor)", comp->queryInterface(kIAudioProcessor, &pobj));
    auto* proc = static_cast<IAudioProcessor*>(pobj);
    tmp = nullptr;
    out("component.queryInterface(FUnknown)", comp->queryInterface(kFUnknown, &tmp));
    if (tmp) static_cast<FUnknown*>(tmp)->release();
    out("component.addRef", comp->addRef());
    out("component.release", comp->release());
    out("initialize", comp->initialize(&host));
    char ccid[16] = {};
    I crc = comp->getControllerClassId(ccid);
    out("getControllerClassId", crc);
    // the edit controller: the component itself (single-component plug-ins) or the class it names
    IEditController* ctl = nullptr;
    bool separate = false;
    void* e = nullptr;
    I qr = comp->queryInterface(kIEditController, &e);
    out("component.queryInterface(IEditController)", qr);
    if (!qr && e) ctl = static_cast<IEditController*>(e);
    else if (!crc && std::any_of(ccid, ccid + 16, [](char c) { return c != 0; })) {
      e = nullptr;
      out("createInstance(IEditController)", fac->createInstance(ccid, kIEditController, &e));
      ctl = static_cast<IEditController*>(e);
      separate = ctl != nullptr;
    }
    if (ctl) controller_step(ctl, separate, comp, host, handler);
    out("setIoMode(offline)", comp->setIoMode(2));
    I chans[2] = {2, 2};
    for (I media = 0; media < 2; media++)
      for (I dir = 0; dir < 2; dir++) {
        I n = comp->getBusCount(media, dir);
        out("getBusCount", n);
        for (I b = 0; b < n && b < 8; b++) {
          BusInfo bi{};
          out("getBusInfo", comp->getBusInfo(media, dir, b, bi));
          if (!media && !b && bi.channelCount > 0) chans[dir] = bi.channelCount;
        }
      }
    RoutingInfo rin{0, 0, 0}, rout{0, 0, 0};
    out("getRoutingInfo", comp->getRoutingInfo(rin, rout));
    out("activateBus(in)", comp->activateBus(0, 0, 0, 1));
    out("activateBus(out)", comp->activateBus(0, 1, 0, 1));
    Mask ain = chans[0] == 1 ? (Mask)1 << 19 : 3, aout = chans[1] == 1 ? (Mask)1 << 19 : 3;
    if (proc) {
      tmp = nullptr;
      out("processor.queryInterface(IComponent)", proc->queryInterface(kIComponent, &tmp));
      if (tmp) static_cast<FUnknown*>(tmp)->release();
      out("processor.addRef", proc->addRef());
      out("processor.release", proc->release());
      out("setBusArrangements", proc->setBusArrangements(&ain, 1, &aout, 1));
      Mask m = 0;
      out("getBusArrangement(in)", proc->getBusArrangement(0, 0, m));
      out("getBusArrangement(out)", proc->getBusArrangement(1, 0, m));
      out("canProcessSampleSize(32)", proc->canProcessSampleSize(0));
      out("canProcessSampleSize(64)", proc->canProcessSampleSize(1));
      out("getLatencySamples", (long)proc->getLatencySamples());
      ProcessSetup setup{2, 0, (I)block, rate};
      out("setupProcessing", proc->setupProcessing(setup));
    }
    out("setActive(1)", comp->setActive(1));
    std::vector<float> y((size_t)frames * 2, 0.0f);
    if (proc) {
      out("setProcessing(1)", proc->setProcessing(1));
      std::vector<float> l((size_t)block), r((size_t)block), ol((size_t)block), orr((size_t)block);
      float* inb[2] = {l.data(), r.data()};
      float* outb[2] = {ol.data(), orr.data()};
      long ok = 0, fail = 0, first_rc = 0;
      Changes outchg;
      for (long s = 0; s < frames; s += block) {
        I n = (I)std::min(block, frames - s);
        for (I i = 0; i < n; i++) { l[i] = x[2 * (s + i)]; r[i] = x[2 * (s + i) + 1]; }
        Changes chg;
        for (U id : params) {
          I idx = 0;
          IParamValueQueue* q = chg.addParameterData(id, idx);
          for (I i = 0; q && i < n; i++) { I k = 0; q->addPoint(i, value, k); }
        }
        AudioBusBuffers ib{chans[0] == 1 ? 1 : 2, 0, inb}, ob{chans[1] == 1 ? 1 : 2, 0, outb};
        ProcessData d{2, 0, n, 1, 1, &ib, &ob, &chg, &outchg, nullptr, nullptr, nullptr};
        I prc = proc->process(d);
        if (prc == 0) {
          ok++;
          for (I i = 0; i < n; i++) { y[2 * (s + i)] = ol[i]; y[2 * (s + i) + 1] = chans[1] == 1 ? ol[i] : orr[i]; }
        } else {
          if (!fail) first_rc = prc;
          fail++;
        }
      }
      char extra[160];
      std::snprintf(extra, sizeof extra, "\"blocks_ok\":%ld,\"blocks_failed\":%ld,\"first_failure_rc\":%ld,"
                    "\"output_parameters\":%d", ok, fail, first_rc, (int)outchg.q.size());
      out("process", fail ? first_rc : 0, extra);
      processed += ok > 0;
      out("getTailSamples", (long)proc->getTailSamples());
      out("setProcessing(0)", proc->setProcessing(0));
    }
    out("setActive(0)", comp->setActive(0));
    MemStream st;
    out("getState", comp->getState(&st));
    Wide p = 0;
    st.seek(0, 0, &p);
    char extra[64];
    std::snprintf(extra, sizeof extra, "\"state_bytes\":%zu", st.data.size());
    out("setState", comp->setState(&st), extra);
    if (ctl) {
      out("controller.setComponentHandler(null)", ctl->setComponentHandler(nullptr));
      if (separate) out("controller.terminate", ctl->terminate());
      out("controller.release(final)", ctl->release());
    }
    out("terminate", comp->terminate());
    if (proc) out("processor.release(final)", proc->release());
    out("component.release(final)", comp->release());
    if (out_path && processed) {
      FILE* f = std::fopen(out_path, "wb");
      if (f) { std::fwrite(y.data(), sizeof(float), y.size(), f); std::fclose(f); }
    }
  }
  out("factory.release(final)", fac->release());
  if (leave) out("ModuleExit", leave() ? 1 : 0);
  dlclose(lib);
  return processed ? 0 : 3;
}
