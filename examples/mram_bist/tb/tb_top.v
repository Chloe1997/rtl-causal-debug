`timescale 1ns/1ps
// Emulates a UVM env: prints UVM-style report lines.
module tb_top;
  reg clk = 0, rst_n = 0, reg_wr = 0; reg [3:0] reg_addr = 0; reg [7:0] reg_wdata = 0;
  wire bist_done, bist_fail; wire [3:0] bist_fail_addr; wire [1:0] tmc_status;
  mram_ss_top u_dut (.*);
  always #5 clk = ~clk;
  task wr(input [3:0] a, input [7:0] d);
    begin @(negedge clk); reg_wr = 1; reg_addr = a; reg_wdata = d; @(negedge clk); reg_wr = 0; end
  endtask
  initial begin
    $dumpfile("sim.vcd"); $dumpvars(0, tb_top);
    #22 rst_n = 1;
    $display("UVM_INFO tb_top.sv(20) @ %0t: uvm_test_top.env.agent.drv [DRV] reset released", $time);
    wr(0, 8'h01); wr(1, 8'hA5); wr(2, 8'h01);
    wait (bist_done);
    @(posedge clk); #1;
    if (bist_fail)
      $display("UVM_ERROR tb_top.sv(27) @ %0t: uvm_test_top.env.scb [BIST_FAIL] March test reported fail: bist_fail=1 fail_addr=0x%0h tmc_status=%b", $time, bist_fail_addr, tmc_status);
    if (tmc_status != 2'b01)
      $display("UVM_ERROR tb_top.sv(29) @ %0t: uvm_test_top.env.scb [STATUS_MISMATCH] tmc_status exp=2'b01 act=2'b%b", $time, tmc_status);
    #50 $display("UVM_INFO tb_top.sv(31) @ %0t: reporter [UVM/REPORT/SERVER] --- UVM Report Summary ---", $time);
    $finish;
  end
endmodule
