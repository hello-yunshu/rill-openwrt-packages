// Research source for the refused Zig + Wasmtime engine profile.
//
// The engine is NOT qualified in this repository: this repository holds no
// audit evidence for the engine's Cargo dependency graph, and the published
// engine assets do not include a verified armv7-musl C API build. Nothing in the
// qualification pipeline builds this file, and evidence claiming a WASM
// capability is rejected by scripts/verify_qualification.py. It is kept only
// as reproducible research input, so it exits non-zero whenever a step fails
// instead of reporting success it did not observe.
const std = @import("std");

const c = @import("wasmtime_c.zig");

// Smallest valid component: header only (0asm, version 13, layer 1).
const empty_component = [_]u8{ 0x00, 0x61, 0x73, 0x6d, 0x0d, 0x00, 0x01, 0x00 };

fn stdoutBytes(io: std.Io, bytes: []const u8) !void {
    try std.Io.File.stdout().writeStreamingAll(io, bytes);
}

fn stderrBytes(io: std.Io, bytes: []const u8) void {
    std.Io.File.stderr().writeStreamingAll(io, bytes) catch {};
}

fn fail(io: std.Io, message: []const u8) noreturn {
    stderrBytes(io, "rill-zig-wasmtime-probe: ");
    stderrBytes(io, message);
    stderrBytes(io, "\n");
    std.process.exit(1);
}

pub fn main(init: std.process.Init) void {
    const io = init.io;
    const config = c.wasm_config_new() orelse fail(io, "engine config allocation failed");
    // wasm_engine_new_with_config takes ownership of the config.
    c.wasmtime_config_wasm_component_model_set(config, true);

    const engine = c.wasm_engine_new_with_config(config) orelse fail(io, "engine creation failed");
    defer c.wasm_engine_delete(engine);

    var component: ?*c.wasmtime_component_t = null;
    const err = c.wasmtime_component_new(engine, &empty_component, empty_component.len, &component);
    if (err != null) fail(io, "component creation failed");
    defer c.wasmtime_component_delete(component);

    // The C API exposes the engine version only as a compile-time macro, so a
    // Zig host can report it only through the header it was built against.
    stdoutBytes(io, "{\"component\":true,\"probe\":\"zig-wasmtime\",\"engine\":\"wasmtime v" ++
        c.WASMTIME_VERSION ++ "\"}\n") catch fail(io, "cannot write result");
}
