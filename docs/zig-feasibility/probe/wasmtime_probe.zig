// Can Zig drive Wasmtime's C API on an OpenWrt musl sysroot, and what does the
// resulting static binary weigh? This mirrors the Rust runtime's hard engine
// dependency (Cranelift + component model) without the Rust host integration.
const std = @import("std");

const c = @import("wasmtime_c.zig");

// Smallest valid component: header only (0asm, version 13, layer 1).
const empty_component = [_]u8{ 0x00, 0x61, 0x73, 0x6d, 0x0d, 0x00, 0x01, 0x00 };

fn writeAll(io: std.Io, bytes: []const u8) void {
    std.Io.File.stdout().writeStreamingAll(io, bytes) catch return;
}

pub fn main(init: std.process.Init) void {
    const io = init.io;
    const config = c.wasm_config_new();
    if (config == null) return;
    // wasm_engine_new_with_config takes ownership of the config.
    c.wasmtime_config_wasm_component_model_set(config, true);

    const engine = c.wasm_engine_new_with_config(config);
    if (engine == null) return;
    defer c.wasm_engine_delete(engine);

    var component: ?*c.wasmtime_component_t = null;
    const err = c.wasmtime_component_new(engine, &empty_component, empty_component.len, &component);
    if (err != null) {
        writeAll(io, "{\"component\":false}\n");
        return;
    }
    defer c.wasmtime_component_delete(component);

    // The C API exposes the engine version only as a compile-time macro, so a
    // Zig host can report it only through the header it was built against.
    writeAll(io, "{\"component\":true,\"zig_wasmtime\":\"ok\",\"engine\":\"wasmtime v");
    writeAll(io, c.WASMTIME_VERSION);
    writeAll(io, "\"}\n");
}
