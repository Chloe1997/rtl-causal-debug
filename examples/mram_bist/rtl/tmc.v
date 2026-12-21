// Test Mode Controller: simple register interface -> BIST control
module tmc (
  input  wire       clk,
  input  wire       rst_n,
  input  wire       reg_wr,
  input  wire [3:0] reg_addr,
  input  wire [7:0] reg_wdata,
  input  wire       bist_done,
  input  wire       bist_fail,
  output reg        test_mode,
  output reg  [7:0] pattern,
  output wire       bist_start,
  output reg  [1:0] tmc_status
);
  reg start_q;
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      test_mode <= 1'b0; pattern <= 8'h00; start_q <= 1'b0;
    end else begin
      start_q <= 1'b0;
      if (reg_wr) begin
        case (reg_addr)
          4'h0: test_mode <= reg_wdata[0];
          4'h1: pattern   <= reg_wdata;
          4'h2: start_q   <= reg_wdata[0] & test_mode;
          default: ;
        endcase
      end
    end
  end
  assign bist_start = start_q;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) tmc_status <= 2'b00;
    else if (bist_done) tmc_status <= {bist_fail, 1'b1};
endmodule
