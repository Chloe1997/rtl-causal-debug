# Debug context: UVM_ERROR [BIST_FAIL] @ 746000.0

- component: `uvm_test_top.env.scb`  (occurrences: 1)
- message: March test reported fail: bist_fail=1 fail_addr=0x0 tmc_status=11
- waveform time: 746000 ticks (1ps), clock period ≈ 10000

## Seed signals (UVM message → RTL)
- `u_mbist.fail` score 9.50 — user id_map[BIST_FAIL] (+3.00); log field 'bist_fail' exact (+1.00); log field 'bist_fail' affix(fail) (+0.60); log field 'fail_addr' affix(fail) (+0.60)
- `u_mbist.fail_addr` score 7.30 — log field 'bist_fail' affix(bist_fail_addr) (+0.60); user field_map[fail_addr] (+2.00); log field 'fail_addr' exact (+1.00); log field 'fail_addr' affix(bist_fail_addr) (+0.60)
- `u_tmc.tmc_status` score 1.40 — log field 'tmc_status' exact (+1.00); word 'tmc_status' exact (+0.40)

_reset released at 22000 — events before it are not expanded_

## Immediate cause cycle of `u_mbist.fail`: 0 → 1 @ 595000
| input | value | prev | stable since | via |
|---|---|---|---|---|
| `u_mbist.rd_pend` | 1 | 0 | 585000 | seq/lat1[ctrl] |
| `u_mram.rdata` | 0x5a | 0xa5 | 585000 | seq/lat1[ctrl] |
| `u_mbist.exp_q` | 0xa5 | 0x00 | 265000 | seq/lat1[ctrl] |
| `u_tmc.start_q` | 0 | 1 | 85000 | seq/lat1[ctrl] |

> operand relation: **inverted** — u_mram.rdata=0x5a is bitwise ~u_mbist.exp_q=0xa5 (all 8 bits differ)

## Immediate cause cycle of `u_mbist.fail_addr`: unchanged since reset (= 0x0); inputs at last edge before 746000
| input | value | prev | stable since | via |
|---|---|---|---|---|
| `u_mbist.rd_addr_q` | 0xf | 0xe | 735000 | seq/lat1[data] |
| `u_mbist.rd_pend` | 1 | 0 | 585000 | seq/lat1[ctrl] |
| `u_mram.rdata` | 0x5a | 0xa5 | 585000 | seq/lat1[ctrl] |
| `u_mbist.exp_q` | 0xa5 | 0x00 | 265000 | seq/lat1[ctrl] |
| `u_mbist.fail` | 1 | 0 | 595000 | seq/lat1[ctrl] |
| `u_tmc.start_q` | 0 | 1 | 85000 | seq/lat1[ctrl] |

> operand relation: **inverted** — u_mram.rdata=0x5a is bitwise ~u_mbist.exp_q=0xa5 (all 8 bits differ)

## Immediate cause cycle of `u_tmc.tmc_status`: 0x0 → 0x3 @ 745000
| input | value | prev | stable since | via |
|---|---|---|---|---|
| `u_mbist.done` | 1 | 0 | 735000 | seq/lat1[ctrl] |
| `u_mbist.fail` | 1 | 0 | 595000 | seq/lat1[data] |

## Ranked suspects (temporal back-trace)
| # | signal | value | time | depth | score | why |
|---|---|---|---|---|---|---|
| 1 | `u_mram.rdata` | 0x5a | 594999 | 1 | 2.28 | changed 1.0 cycles before use; control/enable path; compare operand: u_mram.rdata=0x5a is bitwise ~u_mbist.exp_q=0xa5 (all 8 bits differ) |
| 2 | `u_mbist.exp_q` | 0xa5 | 594999 | 1 | 1.767 | control/enable path; compare operand: u_mram.rdata=0x5a is bitwise ~u_mbist.exp_q=0xa5 (all 8 bits differ) |
| 3 | `u_mbist.state` | 0x1 | 94999 | 3 | 1.551 | changed 1.0 cycles before use; control/enable path; FSM state = S_W0 |
| 4 | `u_mbist.rd_pend` | 1 | 594999 | 1 | 1.48 | changed 1.0 cycles before use; control/enable path |
| 5 | `reg_wr` | 0 | 84999 | 2 | 1.421 | changed 0.5 cycles before use; control/enable path; primary input / boundary (stimulus?) |
| 6 | `reg_addr` | 0x2 | 74999 | 3 | 1.239 | changed 0.5 cycles before use; held value re-captured (same-value assignment possible); control/enable path; primary input / boundary (stimulus?) |
| 7 | `u_mbist.mem_we` | 0 | 584999 | 2 | 1.217 | changed 1.0 cycles before use; control/enable path |
| 8 | `u_mbist.rd_addr_q` | 0xf | 744999 | 1 | 1.034 | changed 1.0 cycles before use; held value re-captured (same-value assignment possible) |
| 9 | `u_tmc.start_q` | 0 | 594999 | 1 | 0.967 | control/enable path |
| 10 | `reg_wdata` | 0x01 | 34999 | 3 | 0.939 | changed 0.5 cycles before use; primary input / boundary (stimulus?) |
| 11 | `u_mbist.last` | 1 | 244999 | 4 | 0.936 | changed 1.0 cycles before use; control/enable path |
| 12 | `u_mbist.mem_addr` | 0x0 | 584999 | 2 | 0.917 | changed 1.0 cycles before use |

## Causal chains (seed ← … ← suspect)
- u_mbist.fail=1@746000  ←  u_mram.rdata=0x5a@594999 ⟵seq/lat1[ctrl]
- u_mbist.fail=1@746000  ←  u_mbist.exp_q=0xa5@594999 ⟵seq/lat1[ctrl]
- u_mbist.fail=1@746000  ←  u_mbist.rd_pend=1@594999 ⟵seq/lat1[ctrl]  ←  u_mbist.mem_ce=1@584999 ⟵seq/lat1[data]  ←  u_mbist.state=0x1(S_W0)@94999 ⟵seq/lat1[ctrl]
- u_mbist.fail=1@746000  ←  u_mbist.rd_pend=1@594999 ⟵seq/lat1[ctrl]
- u_mbist.fail=1@746000  ←  u_tmc.start_q=0@594999 ⟵seq/lat1[ctrl]  ←  reg_wr=0@84999 ⟵seq/lat1[ctrl]
- u_mbist.fail=1@746000  ←  u_tmc.start_q=0@594999 ⟵seq/lat1[ctrl]  ←  u_tmc.test_mode=1@84999 ⟵seq/lat1[data]  ←  reg_addr=0x2@74999 ⟵seq/lat1[ctrl](hold)

## Evidence tree of `u_mbist.fail` (hold = value re-captured at last edge)
```
u_mbist.fail = 1 @746000
  u_mbist.exp_q = 0xa5 @594999 <seq/lat1 ctrl>
    u_mbist.cmd_exp = 0xa5 @584999 <seq/lat1 data> [hold]
      u_mbist.state = 0x4(S_R1) @574999 <seq/lat1 ctrl> [hold]
      u_tmc.pattern = 0xa5 @574999 <seq/lat1 data> [hold]
        reg_addr = 0x2 @564999 <seq/lat1 ctrl> [hold]
        reg_wdata = 0x01 @564999 <seq/lat1 data> [hold]
        reg_wr = 0 @564999 <seq/lat1 ctrl> [hold]
    u_mbist.cmd_exp = 0xa5 @264999 <seq/lat1 data>
      u_mbist.state = 0x2(S_R0) @254999 <seq/lat1 ctrl>
        u_mbist.last = 1 @244999 <seq/lat1 ctrl>
        u_tmc.start_q = 0 @244999 <seq/lat1 ctrl>
      u_tmc.pattern = 0xa5 @254999 <seq/lat1 data>
        reg_addr = 0x2 @244999 <seq/lat1 ctrl> [hold]
        reg_wdata = 0x01 @244999 <seq/lat1 data> [hold]
        reg_wr = 0 @244999 <seq/lat1 ctrl> [hold]
        reg_addr = 0x1 @54999 <seq/lat1 ctrl>
        reg_wdata = 0xa5 @54999 <seq/lat1 data>
        reg_wr = 1 @54999 <seq/lat1 ctrl>
  u_mbist.rd_pend = 1 @594999 <seq/lat1 ctrl>
    u_mbist.mem_ce = 1 @584999 <seq/lat1 data>
      u_mbist.state = 0x4(S_R1) @574999 <seq/lat1 ctrl> [hold]
        u_mbist.last = 1 @564999 <seq/lat1 ctrl>
        u_tmc.start_q = 0 @564999 <seq/lat1 ctrl>
      u_mbist.state = 0x1(S_W0) @94999 <seq/lat1 ctrl>
        u_mbist.last = 0 @84999 <seq/lat1 ctrl> [since-reset]
        u_tmc.start_q = 1 @84999 <seq/lat1 ctrl>
    u_mbist.mem_we = 0 @584999 <seq/lat1 data>
      u_mbist.state = 0x4(S_R1) @574999 <seq/lat1 ctrl>
  u_mram.rdata = 0x5a @594999 <seq/lat1 ctrl>
    u_mbist.mem_addr = 0x0 @584999 <seq/lat1 addr>
      u_mbist.idx = 0x0 @574999 <seq/lat1 data>
        u_mbist.last = 1 @564999 <seq/lat1 ctrl>
        u_mbist.state = 0x3(S_W1) @564999 <seq/lat1 ctrl>
        u_tmc.start_q = 0 @564999 <seq/lat1 ctrl>
      u_mbist.state = 0x4(S_R1) @574999 <seq/lat1 ctrl>
    u_mbist.mem_ce = 1 @584999 <seq/lat1 ctrl>
    u_mbist.mem_we = 0 @584999 <seq/lat1 ctrl>
    u_mram.mem = ? @584999 <seq/lat1 data> [last_write@275000]
      u_mbist.mem_addr = 0x0 @274999 <seq/lat1 addr>
        u_mbist.idx = 0x0 @254999 <seq/lat1 data>
        u_mbist.state = 0x2(S_R0) @254999 <seq/lat1 ctrl>
      u_mbist.mem_ce = 1 @274999 <seq/lat1 ctrl,en>
        u_mbist.state = 0x3(S_W1) @264999 <seq/lat1 ctrl> [hold]
      u_mbist.mem_wdata = 0x5a @274999 <seq/lat1 data>
        u_mbist.state = 0x3(S_W1) @264999 <seq/lat1 ctrl>
        u_tmc.pattern = 0xa5 @264999 <seq/lat1 data>
      u_mbist.mem_we = 1 @274999 <seq/lat1 ctrl,en>
        u_mbist.state = 0x3(S_W1) @264999 <seq/lat1 ctrl>
  u_tmc.start_q = 0 @594999 <seq/lat1 ctrl>
  ... (truncated; use temporal_backtrace for more)
```

## FSM activity in window
- `u_mbist.state`: 565000:S_R1, 725000:S_DONE, 735000:S_IDLE

## Assignment sites of suspects
- `u_mram.rdata`
    - rtl/mram_model.v:12: `if (ce & ~we) rdata <= mem[addr];`   ⟸ 11: if (ce & we) mem[addr] <= wdata;
- `u_mbist.exp_q`
    - rtl/mbist.v:62: `if (!rst_n) begin rd_pend <= 0; rd_addr_q <= 0; exp_q <= 0; end`   ⟸ 55: default: state <= S_IDLE;
    - rtl/mbist.v:66: `exp_q     <= cmd_exp;`   ⟸ 62: if (!rst_n) begin rd_pend <= 0; rd_addr_q <= 0; exp_q <= 0; end
- `u_mbist.state`
    - rtl/mbist.v:28: `state <= S_IDLE; idx <= 0; mem_ce <= 0; mem_we <= 0; mem_addr <= 0; mem_wdata <= 0;`   ⟸ 27: if (!rst_n) begin
    - rtl/mbist.v:33: `S_IDLE: if (start) begin state <= S_W0; idx <= 0; done <= 0; end`   ⟸ 32: case (state)
    - rtl/mbist.v:36: `if (last) begin idx <= 0; state <= S_R0; end`   ⟸ 34: S_W0: begin
    - rtl/mbist.v:41: `state <= S_W1;`   ⟸ 39: S_R0: begin
    - rtl/mbist.v:45: `if (last) begin idx <= 0; state <= S_R1; end`   ⟸ 43: S_W1: begin
    - rtl/mbist.v:46: `else begin idx <= idx + 1'b1; state <= S_R0; end`   ⟸ 45: if (last) begin idx <= 0; state <= S_R1; end
    - rtl/mbist.v:51: `if (last) state <= S_DONE;`   ⟸ 48: S_R1: begin
    - rtl/mbist.v:54: `S_DONE: begin done <= 1; state <= S_IDLE; end`   ⟸ 51: if (last) state <= S_DONE;
    - rtl/mbist.v:55: `default: state <= S_IDLE;`   ⟸ 54: S_DONE: begin done <= 1; state <= S_IDLE; end
- `u_mbist.rd_pend`
    - rtl/mbist.v:62: `if (!rst_n) begin rd_pend <= 0; rd_addr_q <= 0; exp_q <= 0; end`   ⟸ 55: default: state <= S_IDLE;
    - rtl/mbist.v:64: `rd_pend   <= mem_ce & ~mem_we;`   ⟸ 62: if (!rst_n) begin rd_pend <= 0; rd_addr_q <= 0; exp_q <= 0; end
- `u_mbist.fail`
    - rtl/mbist.v:71: `if (!rst_n) begin fail <= 0; fail_addr <= 0; end`   ⟸ 62: if (!rst_n) begin rd_pend <= 0; rd_addr_q <= 0; exp_q <= 0; end
    - rtl/mbist.v:72: `else if (start) fail <= 0;`   ⟸ 71: if (!rst_n) begin fail <= 0; fail_addr <= 0; end
    - rtl/mbist.v:74: `fail <= 1; fail_addr <= rd_addr_q;`   ⟸ 73: else if (rd_pend && (mem_rdata != exp_q) && !fail) begin
- `u_mbist.cmd_exp`
    - rtl/mbist.v:29: `cmd_exp <= 0; done <= 0;`   ⟸ 27: if (!rst_n) begin
    - rtl/mbist.v:40: `mem_ce <= 1; mem_we <= 0; mem_addr <= idx; cmd_exp <= pattern;`   ⟸ 39: S_R0: begin
    - rtl/mbist.v:50: `cmd_exp <= pattern;`   ⟸ 48: S_R1: begin
- `u_tmc.pattern`
    - rtl/tmc.v:18: `test_mode <= 1'b0; pattern <= 8'h00; start_q <= 1'b0;`   ⟸ 17: if (!rst_n) begin
    - rtl/tmc.v:24: `4'h1: pattern   <= reg_wdata;`   ⟸ 22: case (reg_addr)
- `u_tmc.start_q`
    - rtl/tmc.v:31: `assign bist_start = start_q;`   ⟸ 26: default: ;
    - rtl/tmc.v:18: `test_mode <= 1'b0; pattern <= 8'h00; start_q <= 1'b0;`   ⟸ 17: if (!rst_n) begin
    - rtl/tmc.v:20: `start_q <= 1'b0;`   ⟸ 17: if (!rst_n) begin
    - rtl/tmc.v:25: `4'h2: start_q   <= reg_wdata[0] & test_mode;`   ⟸ 22: case (reg_addr)

## RTL that drives the seeds / suspects
**u_mbist.fail** — `rtl/mbist.v:70.3-76.6`
```verilog
   69  
   70>   always @(posedge clk or negedge rst_n) begin
   71>     if (!rst_n) begin fail <= 0; fail_addr <= 0; end
   72>     else if (start) fail <= 0;
   73>     else if (rd_pend && (mem_rdata != exp_q) && !fail) begin
   74>       fail <= 1; fail_addr <= rd_addr_q;
   75>     end
   76>   end
   77  endmodule
```
**u_tmc.tmc_status** — `rtl/tmc.v:32.3-34.57`
```verilog
   31    assign bist_start = start_q;
   32>   always @(posedge clk or negedge rst_n)
   33>     if (!rst_n) tmc_status <= 2'b00;
   34>     else if (bist_done) tmc_status <= {bist_fail, 1'b1};
   35  endmodule
```
**u_mram.rdata** — `rtl/mram_model.v:10.3-13.6`
```verilog
    9    reg [DW-1:0] mem [0:(1<<AW)-1];
   10>   always @(posedge clk) begin
   11>     if (ce & we) mem[addr] <= wdata;
   12>     if (ce & ~we) rdata <= mem[addr];
   13>   end
   14  endmodule
```
**u_mram.rdata** — `rtl/mram_model.v:9.16-9.19`
```verilog
    8  );
    9>   reg [DW-1:0] mem [0:(1<<AW)-1];
   10    always @(posedge clk) begin
```
**u_mbist.exp_q** — `rtl/mbist.v:61.3-68.6`
```verilog
   60    // read-compare pipeline (memory has 1-cycle read latency)
   61>   always @(posedge clk or negedge rst_n) begin
   62>     if (!rst_n) begin rd_pend <= 0; rd_addr_q <= 0; exp_q <= 0; end
   63>     else begin
   64>       rd_pend   <= mem_ce & ~mem_we;
   65>       rd_addr_q <= mem_addr;
   66>       exp_q     <= cmd_exp;
   67>     end
   68>   end
   69  
```
**u_mbist.state** — `rtl/mbist.v:26.3-58.6`
```verilog
   25  
   26>   always @(posedge clk or negedge rst_n) begin
   27>     if (!rst_n) begin
   28>       state <= S_IDLE; idx <= 0; mem_ce <= 0; mem_we <= 0; mem_addr <= 0; mem_wdata <= 0;
   29>       cmd_exp <= 0; done <= 0;
   30>     end else begin
   31>       mem_ce <= 1'b0; mem_we <= 1'b0;
   32>       case (state)
   33>         S_IDLE: if (start) begin state <= S_W0; idx <= 0; done <= 0; end
   34>         S_W0: begin
   35>           mem_ce <= 1; mem_we <= 1; mem_addr <= idx; mem_wdata <= pattern;
   36>           if (last) begin idx <= 0; state <= S_R0; end
   37>           else idx <= idx + 1'b1;
   38>         end
   39>         S_R0: begin
   40>           mem_ce <= 1; mem_we <= 0; mem_addr <= idx; cmd_exp <= pattern;
   41>           state <= S_W1;
   42>         end
   43>         S_W1: begin
   44>           mem_ce <= 1; mem_we <= 1; mem_addr <= idx; mem_wdata <= ~pattern;
   45>           if (last) begin idx <= 0; state <= S_R1; end
   46>           else begin idx <= idx + 1'b1; state <= S_R0; end
   47>         end
   48>         S_R1: begin
   49>           mem_ce <= 1; mem_we <= 0; mem_addr <= idx;
   50>           cmd_exp <= pattern;
   51>           if (last) state <= S_DONE;
   52>           else idx <= idx + 1'b1;
   53>         end
   54>         S_DONE: begin done <= 1; state <= S_IDLE; end
```

## Waveform window [586000, 746000]
- `u_mbist.fail`: 5000:0, 595000:1
- `u_mbist.fail_addr`: 5000:0x0
- `u_tmc.tmc_status`: 5000:0x0, 745000:0x3
- `u_mram.rdata`: 585000:0x5a
- `u_mbist.exp_q`: 265000:0xa5
- `u_mbist.state`: 565000:S_R1, 725000:S_DONE, 735000:S_IDLE
- `u_mbist.rd_pend`: 585000:1, 745000:0
- `reg_wr`: 80000:0
- `reg_addr`: 70000:0x2
- `u_mbist.mem_we`: 575000:0
- `u_mbist.rd_addr_q`: 625000:0x4, 635000:0x5, 645000:0x6, 655000:0x7, 665000:0x8, 675000:0x9, 685000:0xa, 695000:0xb, 705000:0xc, 715000:0xd, 725000:0xe, 735000:0xf
