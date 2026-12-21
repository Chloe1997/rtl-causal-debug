// Simplified March: up(W p) ; up(R p, W ~p) ; up(R ~p)
// Memory commands are registered: command issued at edge k, memory acts at k+1.
module mbist #(parameter AW = 4, DW = 8) (
  input  wire          clk,
  input  wire          rst_n,
  input  wire          start,
  input  wire [DW-1:0] pattern,
  output reg           mem_ce,
  output reg           mem_we,
  output reg  [AW-1:0] mem_addr,
  output reg  [DW-1:0] mem_wdata,
  input  wire [DW-1:0] mem_rdata,
  output reg           done,
  output reg           fail,
  output reg  [AW-1:0] fail_addr
);
  localparam S_IDLE = 3'd0, S_W0 = 3'd1, S_R0 = 3'd2, S_W1 = 3'd3, S_R1 = 3'd4, S_DONE = 3'd5;
  reg [2:0]    state;
  reg [AW-1:0] idx;
  reg [DW-1:0] cmd_exp;     // expected data travelling with a read command
  reg          rd_pend;
  reg [AW-1:0] rd_addr_q;
  reg [DW-1:0] exp_q;
  wire last = (idx == {AW{1'b1}});

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      state <= S_IDLE; idx <= 0; mem_ce <= 0; mem_we <= 0; mem_addr <= 0; mem_wdata <= 0;
      cmd_exp <= 0; done <= 0;
    end else begin
      mem_ce <= 1'b0; mem_we <= 1'b0;
      case (state)
        S_IDLE: if (start) begin state <= S_W0; idx <= 0; done <= 0; end
        S_W0: begin
          mem_ce <= 1; mem_we <= 1; mem_addr <= idx; mem_wdata <= pattern;
          if (last) begin idx <= 0; state <= S_R0; end
          else idx <= idx + 1'b1;
        end
        S_R0: begin
          mem_ce <= 1; mem_we <= 0; mem_addr <= idx; cmd_exp <= pattern;
          state <= S_W1;
        end
        S_W1: begin
          mem_ce <= 1; mem_we <= 1; mem_addr <= idx; mem_wdata <= ~pattern;
          if (last) begin idx <= 0; state <= S_R1; end
          else begin idx <= idx + 1'b1; state <= S_R0; end
        end
        S_R1: begin
          mem_ce <= 1; mem_we <= 0; mem_addr <= idx;
          cmd_exp <= pattern;
          if (last) state <= S_DONE;
          else idx <= idx + 1'b1;
        end
        S_DONE: begin done <= 1; state <= S_IDLE; end
        default: state <= S_IDLE;
      endcase
    end
  end

  // read-compare pipeline (memory has 1-cycle read latency)
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin rd_pend <= 0; rd_addr_q <= 0; exp_q <= 0; end
    else begin
      rd_pend   <= mem_ce & ~mem_we;
      rd_addr_q <= mem_addr;
      exp_q     <= cmd_exp;
    end
  end

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin fail <= 0; fail_addr <= 0; end
    else if (start) fail <= 0;
    else if (rd_pend && (mem_rdata != exp_q) && !fail) begin
      fail <= 1; fail_addr <= rd_addr_q;
    end
  end
endmodule
