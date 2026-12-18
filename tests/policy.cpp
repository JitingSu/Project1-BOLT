// Stand-ins for the subset of LLVM types needed by the extracted function bodies.
// check_patch.py supplies implementation.inc from the actual patched source.
#include <algorithm>
#include <cassert>
#include <cinttypes>
#include <cstdio>
#include <limits>
#include <map>
#include <string>
#include <vector>
#define LLVM_DEBUG(...)
enum class LoopPolicy { Off, Skip, Cap8 };
static LoopPolicy HotSelfLoop = LoopPolicy::Cap8;
static bool ReportSelfLoop = false;
struct MCCodeEmitter {};
struct BinaryBasicBlock {
  uint64_t count=0, size=38, align=0, maxBytes=0;
  std::vector<BinaryBasicBlock*> edges;
  uint64_t getKnownExecutionCount() const { return count; }
  auto &successors() { return edges; }
  BinaryBasicBlock *getFallthrough() { return nullptr; }
  struct BI { uint64_t Count; };
  BI getBranchInfo(BinaryBasicBlock &) { return {0}; }
  int begin() { return 0; }
  uint64_t end() { return size; }
  uint32_t getOffset() { return 0; }
  void setAlignment(uint64_t x) { align=x; }
  void setAlignmentMaxBytes(uint64_t x) { maxBytes=x; }
};
struct BinaryContext;
struct BinaryFunction {
  BinaryContext *ctx=nullptr;
  bool valid=true, simple=true;
  std::vector<BinaryBasicBlock*> nodes;
  auto &getLayout() { return *this; }
  auto &blocks() { return nodes; }
  bool hasValidProfile() { return valid; }
  bool isSimple() { return simple; }
  uint64_t getKnownExecutionCount() { return 1; }
  std::string getPrintName() { return "test"; }
  BinaryContext &getBinaryContext() { return *ctx; }
};
struct BinaryContext {
  bool x86=true, AlignBlocks=true, PreserveBlocksAlignment=false;
  uint64_t BlockAlignment=16, AlignBlocksThreshold=800, AlignBlocksMinSize=0;
  std::map<int,BinaryFunction> f;
  auto &getBinaryFunctions() { return f; }
  bool isX86() { return x86; }
  uint64_t computeCodeSize(int, uint64_t bytes, const MCCodeEmitter *) const { return bytes; }
};
struct AlignerPass {
  static void alignBlocks(BinaryFunction &, const MCCodeEmitter *, uint64_t);
};
#include "implementation.inc"
int main() {
  BinaryContext c;
  BinaryBasicBlock a,b;
  BinaryFunction &f=c.f[0];
  f.ctx=&c; f.nodes={&a,&b};
  auto threshold=[&] { return getSelfLoopMinimum(c); };
  assert(threshold()==0);
  a.count=100;
  assert(threshold()==1);
  b.count=1;
  assert(threshold()==2);
  c.x86=false; assert(threshold()==0); c.x86=true;
  c.PreserveBlocksAlignment=true; assert(threshold()==0); c.PreserveBlocksAlignment=false;
  f.valid=false; assert(threshold()==0); f.valid=true;
  f.simple=false; assert(threshold()==0); f.simple=true;
  a.count=UINT64_MAX; assert(threshold()==0);
  b.count=0; assert(threshold()==UINT64_MAX/100+1);
  puts("PASS isolated guards, rounding, zero, overflow and UINT64_MAX");
  a.count=100; b.count=9900;
  a.edges={&b}; b.edges={&a};
  auto apply=[&] {
    a.align=0; a.maxBytes=0;
    AlignerPass::alignBlocks(f,nullptr,threshold());
    return a.maxBytes;
  };
  assert(apply()==15); // Two-block cycle, no direct self-edge.
  a.edges={&a,&b}; assert(apply()==8 && a.align==16);
  a.size=6; assert(apply()==6); // Existing stricter budget.
  a.size=38; b.count=9901; assert(apply()==15);
  b.count=9900; HotSelfLoop=LoopPolicy::Skip; assert(apply()==0 && !a.align);
  HotSelfLoop=LoopPolicy::Off; assert(apply()==15);
  puts("PASS isolated two-block cycle, direct edge, 6-byte cap, threshold, skip and off");
}
