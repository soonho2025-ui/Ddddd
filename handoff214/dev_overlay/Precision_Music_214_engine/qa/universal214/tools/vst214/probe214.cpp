// probe214: a VST3 conformance probe plug-in for the legacy package's own Linux hosts (214 phase 4).
//
// Written for this engine (abi214.hpp; not part of the package, includes none of its files). One "Audio Module
// Class" with a stereo pass-through processor, no latency, no tail and no controller. Besides passing the audio
// through unchanged it calls, at each point where the VST3 interface lets a plug-in call into its host, every
// host-side method a plug-in may call there:
//   IComponent::initialize   the host context's queryInterface(IHostApplication), IHostApplication::getName,
//                            IHostApplication::createInstance(IMessage) (a host without object creation refuses it
//                            and returns no object) and release
//   IAudioProcessor::process the input IParameterChanges (getParameterCount, getParameterData) and each input
//                            IParamValueQueue (getParameterId, getPointCount, getPoint), then the write methods of the
//                            INPUT changes (addParameterData) and of each input queue (addPoint): input automation is
//                            read-only for a plug-in, so a conforming host refuses both (null queue / non-zero
//                            result); when the host provides output changes, addParameterData + addPoint there
//   getState / setState      IBStream queryInterface, tell, write or read, seek (current, set, end), tell, release
// The package's own plug-ins call only some of these, so some host-side methods of the package's hosts never run
// with them. Every call and its result are appended as one JSON line to the file named by PROBE214_LOG (if set).
#include "abi214.hpp"
#include <atomic>
#include <cmath>
#include <cstdio>
#include <cstdlib>

using namespace v3;

static const char kIMessage[] = "\x93\x6f\x03\x3b\xc6\xc0\x47\xdb\xbb\x08\x82\xf8\x13\xc1\xe6\x13";
static const char kProbeCid[17] = "PM214ProbeCore01";
static const char kMagic[17] = "PM214-PROBE-ST01";

static void note(const char* call, long rc, const char* extra = nullptr) {
  const char* p = std::getenv("PROBE214_LOG");
  if (!p) return;
  FILE* f = std::fopen(p, "a");
  if (!f) return;
  std::fprintf(f, "{\"call\":\"%s\",\"rc\":%ld%s%s}\n", call, rc, extra ? "," : "", extra ? extra : "");
  std::fclose(f);
}

struct State { char magic[16]; U blocks, check; };

struct Probe final : IComponent, IAudioProcessor {
  std::atomic<U> refs{1};
  bool ready = false, active = false, processing = false, logged_in = false, logged_out = false;
  U blocks = 0;
  B bus[2] = {1, 1};
  long refused_points = 0, refused_queues = 0, accepted_points = 0, accepted_queues = 0, output_points = 0;

  I queryInterface(TUID iid, void** obj) override {
    if (!obj) return kInvalid;
    *obj = nullptr;
    if (same(iid, kFUnknown) || same(iid, kIPluginBase) || same(iid, kIComponent)) *obj = static_cast<IComponent*>(this);
    else if (same(iid, kIAudioProcessor)) *obj = static_cast<IAudioProcessor*>(this);
    if (!*obj) return kNoInterface;
    addRef();
    return kOk;
  }
  U addRef() override { return ++refs; }
  U release() override { U n = --refs; if (!n) delete this; return n; }

  I initialize(FUnknown* ctx) override {
    if (!ctx || ready) return kFalse;
    void* app = nullptr;
    I rc = ctx->queryInterface(kIHostApplication, &app);
    note("host.queryInterface(IHostApplication)", rc);
    if (!rc && app) {
      auto* h = static_cast<IHostApplication*>(app);
      char16_t name[128] = {};
      I nr = h->getName(name);
      char extra[200] = "\"name\":\"";
      size_t k = std::strlen(extra);
      for (int i = 0; i < 128 && name[i] && k < sizeof extra - 3; i++)
        extra[k++] = (name[i] >= 32 && name[i] < 127 && name[i] != '"' && name[i] != '\\') ? (char)name[i] : '?';
      extra[k++] = '"'; extra[k] = 0;
      note("host.getName", nr, extra);
      void* made = &made;                       // a refusing host must set it to null
      I cr = h->createInstance(kIMessage, kIMessage, &made);
      note("host.createInstance(IMessage)", cr, made ? "\"object\":\"returned\"" : "\"object\":null");
      if (!cr && made) static_cast<FUnknown*>(made)->release();
      note("host.release", (long)h->release());
    }
    ready = true;
    return kOk;
  }
  I terminate() override {
    if (!ready) return kFalse;
    char extra[240];
    std::snprintf(extra, sizeof extra, "\"blocks\":%u,\"input_points_refused\":%ld,\"input_queues_refused\":%ld,"
                  "\"input_points_accepted\":%ld,\"input_queues_accepted\":%ld,\"output_points\":%ld",
                  blocks, refused_points, refused_queues, accepted_points, accepted_queues, output_points);
    note("terminate", 0, extra);
    ready = false;
    return kOk;
  }
  I getControllerClassId(char* cid) override { if (cid) std::memset(cid, 0, 16); return kFalse; }
  I setIoMode(I) override { return kOk; }
  I getBusCount(I media, I dir) override { return media == 0 && (dir == 0 || dir == 1) ? 1 : 0; }
  I getBusInfo(I media, I dir, I index, BusInfo& b) override {
    if (media != 0 || index != 0 || (dir != 0 && dir != 1)) return kInvalid;
    b = BusInfo{};
    b.mediaType = 0; b.direction = dir; b.channelCount = 2; b.busType = 0; b.flags = 1;
    const char16_t* n = dir ? u"Output" : u"Input";
    for (int i = 0; n[i]; i++) b.name[i] = n[i];
    return kOk;
  }
  I getRoutingInfo(RoutingInfo&, RoutingInfo&) override { return kNotImplemented; }
  I activateBus(I media, I dir, I index, B state) override {
    if (media != 0 || index != 0 || (dir != 0 && dir != 1)) return kInvalid;
    bus[dir] = state;
    return kOk;
  }
  I setActive(B state) override { if (!ready) return kFalse; active = state != 0; return kOk; }

  // state: the magic, the processed block count and a check word, through every IBStream method
  I getState(IBStream* s) override {
    if (!s) return kInvalid;
    void* q = nullptr;
    I qr = s->queryInterface(kIBStream, &q);
    note("stream.queryInterface(IBStream)", qr);
    IBStream* io = (!qr && q) ? static_cast<IBStream*>(q) : s;
    Wide start = -1, here = -1, at = -1, end = -1;
    I t0 = io->tell(&start);
    State st{};
    std::memcpy(st.magic, kMagic, 16);
    st.blocks = blocks; st.check = blocks ^ 0x50523134u;
    I n = 0;
    I w = io->write(&st, (I)sizeof st, &n);
    I s1 = io->seek(0, 1, &here);               // current position, no move
    I s2 = io->seek(start, 0, &at);             // back to where the state starts
    I s3 = io->seek(0, 2, &end);                // and to its end again
    Wide pos = -1;
    I t1 = io->tell(&pos);
    char extra[220];
    std::snprintf(extra, sizeof extra, "\"tell\":%d,\"write\":%d,\"written\":%d,\"seek_cur\":%d,\"seek_set\":%d,"
                  "\"seek_end\":%d,\"tell_end\":%d,\"start\":%lld,\"end\":%lld", t0, w, n, s1, s2, s3, t1,
                  (long long)start, (long long)pos);
    note("getState", 0, extra);
    if (!qr && q) note("stream.release", (long)io->release());   // a successful queryInterface is released
    return (!t0 && !w && n == (I)sizeof st && !s1 && !s2 && !s3 && !t1) ? kOk : kFalse;
  }
  I setState(IBStream* s) override {
    if (!s || !ready) return kInvalid;
    void* q = nullptr;
    I qr = s->queryInterface(kIBStream, &q);
    note("stream.queryInterface(IBStream)", qr);
    IBStream* io = (!qr && q) ? static_cast<IBStream*>(q) : s;
    Wide start = -1, here = -1, at = -1, pos = -1;
    I t0 = io->tell(&start);
    State a{}, b{};
    I n = 0, m = 0;
    I r1 = io->read(&a, (I)sizeof a, &n);
    I s1 = io->seek(0, 1, &here);
    I s2 = io->seek(start, 0, &at);             // read the same bytes again from the start
    I r2 = io->read(&b, (I)sizeof b, &m);
    I t1 = io->tell(&pos);
    bool valid = !r1 && !r2 && n == (I)sizeof a && m == n && !std::memcmp(&a, &b, sizeof a) &&
                 !std::memcmp(a.magic, kMagic, 16) && a.check == (a.blocks ^ 0x50523134u);
    char extra[220];
    std::snprintf(extra, sizeof extra, "\"tell\":%d,\"read\":%d,\"read_again\":%d,\"seek_cur\":%d,\"seek_set\":%d,"
                  "\"tell_end\":%d,\"valid\":%s,\"blocks\":%u", t0, r1, r2, s1, s2, t1, valid ? "true" : "false",
                  a.blocks);
    note("setState", valid ? 0 : 1, extra);
    if (!qr && q) note("stream.release", (long)io->release());   // a successful queryInterface is released
    if (!valid) return kFalse;
    blocks = a.blocks;
    return kOk;
  }

  I setBusArrangements(Mask* in, I nin, Mask* out, I nout) override {
    return (nin == 1 && nout == 1 && in && out && in[0] == 3 && out[0] == 3) ? kOk : kFalse;
  }
  I getBusArrangement(I dir, I index, Mask& arr) override {
    if (index != 0 || (dir != 0 && dir != 1)) return kInvalid;
    arr = 3;
    return kOk;
  }
  I canProcessSampleSize(I s) override { return s == 0 ? kOk : kFalse; }
  U getLatencySamples() override { return 0; }
  I setupProcessing(ProcessSetup& s) override {
    return (s.symbolicSampleSize == 0 && s.maxSamplesPerBlock > 0 && s.sampleRate > 0) ? kOk : kFalse;
  }
  I setProcessing(B state) override { processing = state != 0; return kOk; }
  U getTailSamples() override { return 0; }

  void probe_input(IParameterChanges* c) {
    I n = c->getParameterCount();
    long points = 0;
    for (I k = 0; k < n; k++) {
      IParamValueQueue* q = c->getParameterData(k);
      if (!q) continue;
      (void)q->getParameterId();
      I pts = q->getPointCount();
      for (I j = 0; j < pts; j++) { I off = 0; double v = 0; q->getPoint(j, off, v); ++points; }
      I idx = -1;
      I rc = q->addPoint(0, 0.5, idx);
      (rc ? refused_points : accepted_points)++;
      if (!logged_in) note("input_queue.addPoint", rc);
    }
    U id = 214;
    I idx = -1;
    IParamValueQueue* made = c->addParameterData(id, idx);
    (made ? accepted_queues : refused_queues)++;
    if (!logged_in) {
      char extra[80];
      std::snprintf(extra, sizeof extra, "\"queues\":%d,\"points_read\":%ld,\"queue\":%s", n, points,
                    made ? "\"returned\"" : "null");
      note("input_changes.addParameterData", made ? 0 : 1, extra);
    }
    logged_in = true;
  }
  void probe_output(IParameterChanges* c) {
    U id = 214;
    I idx = -1, k = -1;
    IParamValueQueue* q = c->addParameterData(id, idx);
    I rc = q ? q->addPoint(0, 0.25, k) : kFalse;
    if (q && !rc) ++output_points;
    if (!logged_out) note("output_changes.addParameterData+addPoint", q ? rc : 1);
    logged_out = true;
  }
  I process(ProcessData& d) override {
    if (d.inputParameterChanges) probe_input(d.inputParameterChanges);
    if (d.outputParameterChanges) probe_output(d.outputParameterChanges);
    if (d.numSamples < 0) return kInvalid;
    if (d.numSamples > 0) {
      if (d.numInputs < 1 || d.numOutputs < 1 || !d.inputs || !d.outputs) return kInvalid;
      AudioBusBuffers &i = d.inputs[0], &o = d.outputs[0];
      if (i.numChannels != 2 || o.numChannels != 2 || !i.channelBuffers32 || !o.channelBuffers32) return kInvalid;
      for (int c = 0; c < 2; c++) {
        float* src = i.channelBuffers32[c];
        float* dst = o.channelBuffers32[c];
        if (!src || !dst) return kInvalid;
        if (src != dst) std::memcpy(dst, src, sizeof(float) * (size_t)d.numSamples);
      }
      o.silenceFlags = i.silenceFlags;
    }
    ++blocks;
    return kOk;
  }
};

struct Factory final : IPluginFactory {
  I queryInterface(TUID iid, void** obj) override {
    if (!obj) return kInvalid;
    *obj = (same(iid, kFUnknown) || same(iid, kIPluginFactory)) ? this : nullptr;
    return *obj ? kOk : kNoInterface;
  }
  U addRef() override { return 1; }
  U release() override { return 1; }
  I getFactoryInfo(PFactoryInfo* i) override {
    if (!i) return kInvalid;
    *i = PFactoryInfo{};
    std::strncpy(i->vendor, "universal214 conformance probe", sizeof i->vendor - 1);
    i->flags = 16;
    return kOk;
  }
  I countClasses() override { return 1; }
  I getClassInfo(I k, PClassInfo* c) override {
    if (k != 0 || !c) return kInvalid;
    *c = PClassInfo{};
    std::memcpy(c->cid, kProbeCid, 16);
    c->cardinality = 0x7fffffff;
    std::strncpy(c->category, "Audio Module Class", sizeof c->category - 1);
    std::strncpy(c->name, "Probe214", sizeof c->name - 1);
    return kOk;
  }
  I createInstance(TUID cid, TUID iid, void** obj) override {
    if (!obj) return kInvalid;
    *obj = nullptr;
    if (!same(cid, kProbeCid)) return kFalse;
    auto* p = new Probe;
    I rc = p->queryInterface(iid, obj);
    p->release();
    return rc;
  }
};
static Factory factory;

#define EXPORT extern "C" __attribute__((visibility("default")))
EXPORT bool ModuleEntry(void*) { return true; }
EXPORT bool ModuleExit() { return true; }
EXPORT IPluginFactory* GetPluginFactory() { return &factory; }
