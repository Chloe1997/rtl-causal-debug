module mram_ss_top (
  input  wire       clk,
  input  wire       rst_n,
  input  wire       reg_wr,
  input  wire [3:0] reg_addr,
  input  wire [7:0] reg_wdata,
  output wire       bist_done,
  output wire       bist_fail,
  output wire [3:0] bist_fail_addr,
  output wire [1:0] tmc_status
);
  wire       test_mode, bist_start, ce, we;
  wire [7:0] pattern, wdata, rdata;
  wire [3:0] addr;
  tmc u_tmc (.clk(clk), .rst_n(rst_n), .reg_wr(reg_wr), .reg_addr(reg_addr), .reg_wdata(reg_wdata),
             .bist_done(bist_done), .bist_fail(bist_fail), .test_mode(test_mode), .pattern(pattern),
             .bist_start(bist_start), .tmc_status(tmc_status));
  mbist #(.AW(4), .DW(8)) u_mbist (.clk(clk), .rst_n(rst_n), .start(bist_start), .pattern(pattern),
             .mem_ce(ce), .mem_we(we), .mem_addr(addr), .mem_wdata(wdata), .mem_rdata(rdata),
             .done(bist_done), .fail(bist_fail), .fail_addr(bist_fail_addr));
  mram_model #(.AW(4), .DW(8)) u_mram (.clk(clk), .ce(ce), .we(we), .addr(addr), .wdata(wdata), .rdata(rdata));
endmodule
