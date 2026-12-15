// rill-zig-probe: packaging probe for the experimental Zig build profile.
//
// It measures only what it actually does: CLI argument handling, a file
// SHA-256 path and an Ed25519 trust-key self test. It is not the Runtime, it
// does not implement Bandit or the WASM host contract, and it never reports a
// successful run when one of those steps failed: every error exits non-zero.
const std = @import("std");

const Ed25519 = std.crypto.sign.Ed25519;
const Sha256 = std.crypto.hash.sha2.Sha256;

// Must match docs/zig-feasibility/probe/build-params.json; the collector
// compares the real stdout of this binary against that file.
const probe_version = "0.0.0";

fn stdoutBytes(io: std.Io, bytes: []const u8) !void {
    try std.Io.File.stdout().writeStreamingAll(io, bytes);
}

fn stderrBytes(io: std.Io, bytes: []const u8) void {
    std.Io.File.stderr().writeStreamingAll(io, bytes) catch {};
}

fn fail(io: std.Io, message: []const u8) noreturn {
    stderrBytes(io, "rill-zig-probe: ");
    stderrBytes(io, message);
    stderrBytes(io, "\n");
    std.process.exit(1);
}

fn hexLower(out: []u8, in: []const u8) void {
    const digits = "0123456789abcdef";
    for (in, 0..) |byte, index| {
        out[index * 2] = digits[byte >> 4];
        out[index * 2 + 1] = digits[byte & 0x0f];
    }
}

fn sha256File(io: std.Io, path: []const u8, digest: *[32]u8) !void {
    const file = try std.Io.Dir.cwd().openFile(io, path, .{});
    defer file.close(io);
    var buffer: [16384]u8 = undefined;
    var reader = file.reader(io, &buffer);
    var hash = Sha256.init(.{});
    while (true) {
        const chunk = reader.interface.peekGreedy(1) catch |err| switch (err) {
            error.EndOfStream => break,
            else => return err,
        };
        if (chunk.len == 0) break;
        hash.update(chunk);
        reader.interface.toss(chunk.len);
    }
    hash.final(digest);
}

pub fn main(init: std.process.Init) void {
    const io = init.io;

    var it = init.minimal.args.iterate();
    _ = it.next();
    const command = it.next() orelse fail(io, "missing command (use --version, --self-test or --hash FILE)");

    if (std.mem.eql(u8, command, "--version")) {
        stdoutBytes(io, "rill-zig-probe " ++ probe_version ++ "\n") catch fail(io, "cannot write version");
        return;
    }

    if (std.mem.eql(u8, command, "--self-test")) {
        // Trust-key path: derive a deterministic keypair, sign a model header
        // and verify the signature, plus a known SHA-256 vector.
        const seed: [32]u8 = @splat(7);
        const keypair = Ed25519.KeyPair.generateDeterministic(seed) catch fail(io, "key generation failed");
        const header = "rill-model-pack:v1";
        const signature = keypair.sign(header, null) catch fail(io, "signing failed");
        Ed25519.Signature.verify(signature, header, keypair.public_key) catch fail(io, "signature verification failed");

        var digest: [32]u8 = undefined;
        var hash = Sha256.init(.{});
        hash.update(header);
        hash.final(&digest);
        var hex: [64]u8 = undefined;
        hexLower(&hex, &digest);

        var output: [160]u8 = undefined;
        const line = std.fmt.bufPrint(&output, "{{\"ok\":true,\"probe\":\"zig\",\"sha256\":\"{s}\"}}\n", .{hex}) catch fail(io, "formatting failed");
        stdoutBytes(io, line) catch fail(io, "cannot write self-test result");
        return;
    }

    if (std.mem.eql(u8, command, "--hash")) {
        const path = it.next() orelse fail(io, "--hash requires a file path");
        var digest: [32]u8 = undefined;
        sha256File(io, path, &digest) catch fail(io, "cannot hash the requested file");
        var hex: [64]u8 = undefined;
        hexLower(&hex, &digest);
        var output: [128]u8 = undefined;
        const line = std.fmt.bufPrint(&output, "{{\"ok\":true,\"sha256\":\"{s}\"}}\n", .{hex}) catch fail(io, "formatting failed");
        stdoutBytes(io, line) catch fail(io, "cannot write hash result");
        return;
    }

    fail(io, "unknown command");
}
