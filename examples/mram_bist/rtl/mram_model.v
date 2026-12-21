module mram_model #(parameter AW = 4, DW = 8) (
  input  wire          clk,
  input  wire          ce,
  input  wire          we,
  input  wire [AW-1:0] addr,
  input  wire [DW-1:0] wdata,
  output reg  [DW-1:0] rdata
);
  reg [DW-1:0] mem [0:(1<<AW)-1];
  always @(posedge clk) begin
    if (ce & we) mem[addr] <= wdata;
    if (ce & ~we) rdata <= mem[addr];
  end
endmodule
