// rill-zig-probe: measures what a non-WASM, Rust-free rill-runtime-shaped
// binary looks like when built with Zig against an OpenWrt musl sysroot.
// It mirrors the runtime's cheap paths: CLI arg handling, pack file hashing,
// Ed25519 trust-key verification and a tiny JSON response.
const std = @import("std");

const Ed25519 = std.crypto.sign.Ed25519;
const Sha256 = std.crypto.hash.sha2.Sha256;

fn writeAll(io: std.Io, bytes: []const u8) void {
    std.Io.File.stdout().writeStreamingAll(io, bytes) catch return;
}

fn hexLower(out: []u8, in: []const u8) void {
    const digits = "0123456789abcdef";
    for (in, 0..) |byte, index| {
        out[index * 2] = digits[byte >> 4];
        out[index * 2 + 1] = digits[byte & 0x0f];
    }
}

pub fn main(init: std.process.Init) void {
    const io = init.io;
    const allocator = init.gpa;

    var it = init.minimal.args.iterate();
    _ = it.next();
    var first: ?[]const u8 = null;
    if (it.next()) |arg| first = arg;

    if (first) |arg| {
        if (std.mem.eql(u8, arg, "--version")) {
            writeAll(io, "rill-runtime 1.5.6-zig-probe\n");
            return;
        }
    }

    // Trust-key path: derive a keypair, sign a model header and verify it.
    const seed: [32]u8 = @splat(7);
    const keypair = Ed25519.KeyPair.generateDeterministic(seed) catch return;
    const header = "rill-model-pack:v1";
    const signature = keypair.sign(header, null) catch return;
    Ed25519.Signature.verify(signature, header, keypair.public_key) catch return;

    // Pack path: hash an actual file when one is supplied.
    var digest: [32]u8 = undefined;
    var hash = Sha256.init(.{});
    if (first) |path| {
        const file = std.Io.Dir.cwd().openFile(io, path, .{}) catch return;
        defer file.close(io);
        var buffer: [16384]u8 = undefined;
        var reader = file.reader(io, &buffer);
        while (true) {
            const chunk = reader.interface.peekGreedy(1) catch |err| switch (err) {
                error.EndOfStream => break,
                else => return,
            };
            if (chunk.len == 0) break;
            hash.update(chunk);
            reader.interface.toss(chunk.len);
        }
    } else {
        hash.update(header);
    }
    hash.final(&digest);

    var hex: [64]u8 = undefined;
    hexLower(&hex, &digest);
    writeAll(io, "{\"ok\":true,\"probe\":\"zig\",\"sha256\":\"");
    writeAll(io, &hex);
    writeAll(io, "\"}\n");
    _ = allocator;
}
