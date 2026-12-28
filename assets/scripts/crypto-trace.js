/**
 * @name Crypto API Tracer
 * @category Crypto
 * @platform android
 * @description Traces javax.crypto Cipher/Mac/SecretKeySpec/IvParameterSpec and java.security.MessageDigest usage, logging algorithms, modes, keys, IVs and in/out data as hex + printable UTF-8 (truncated). Use to recover keys, IVs and plaintext handled client-side.
 * @source Friga
 * @author Friga
 */

Java.perform(function () {
    var MAX_BYTES = 256; // truncate logged buffers to keep the console readable

    // --- small hex / printable helpers ---
    function toJsBytes(arr) {
        // Java signed byte[] -> unsigned JS number array
        if (arr === null) return null;
        var out = [];
        for (var i = 0; i < arr.length; i++) {
            out.push(arr[i] & 0xff);
        }
        return out;
    }

    function toHex(bytes) {
        if (bytes === null) return "(null)";
        var truncated = bytes.length > MAX_BYTES;
        var n = truncated ? MAX_BYTES : bytes.length;
        var s = "";
        for (var i = 0; i < n; i++) {
            var h = bytes[i].toString(16);
            if (h.length < 2) h = "0" + h;
            s += h;
        }
        return s + (truncated ? " ...(" + bytes.length + " bytes total)" : "");
    }

    function toPrintable(bytes) {
        if (bytes === null) return "(null)";
        var n = bytes.length > MAX_BYTES ? MAX_BYTES : bytes.length;
        var s = "";
        for (var i = 0; i < n; i++) {
            var c = bytes[i];
            s += (c >= 0x20 && c <= 0x7e) ? String.fromCharCode(c) : ".";
        }
        return s;
    }

    function dump(label, javaBytes) {
        var b = toJsBytes(javaBytes);
        if (b === null) {
            console.log("    " + label + ": (null)");
            return;
        }
        console.log("    " + label + " [" + b.length + " bytes]");
        console.log("      hex : " + toHex(b));
        console.log("      utf8: " + toPrintable(b));
    }

    // --- javax.crypto.Cipher ---
    try {
        var Cipher = Java.use("javax.crypto.Cipher");

        Cipher.getInstance.overload("java.lang.String").implementation = function (t) {
            console.log("[Cipher] getInstance(\"" + t + "\")");
            return this.getInstance(t);
        };
        try {
            Cipher.getInstance.overload("java.lang.String", "java.lang.String").implementation = function (t, p) {
                console.log("[Cipher] getInstance(\"" + t + "\", provider=\"" + p + "\")");
                return this.getInstance(t, p);
            };
        } catch (e) {}

        // init(int, Key)
        try {
            Cipher.init.overload("int", "java.security.Key").implementation = function (mode, key) {
                console.log("[Cipher] init(mode=" + mode + ", alg=" + this.getAlgorithm() + ")");
                return this.init(mode, key);
            };
        } catch (e) {}
        // init(int, Key, AlgorithmParameterSpec)  -> commonly holds the IV
        try {
            Cipher.init.overload("int", "java.security.Key", "java.security.spec.AlgorithmParameterSpec").implementation = function (mode, key, spec) {
                console.log("[Cipher] init(mode=" + mode + ", alg=" + this.getAlgorithm() + ", spec=" + spec + ")");
                return this.init(mode, key, spec);
            };
        } catch (e) {}

        // doFinal variants
        try {
            Cipher.doFinal.overload("[B").implementation = function (input) {
                console.log("[Cipher] doFinal(input) alg=" + this.getAlgorithm());
                dump("in ", input);
                var out = this.doFinal(input);
                dump("out", out);
                return out;
            };
        } catch (e) {}
        try {
            Cipher.doFinal.overload().implementation = function () {
                console.log("[Cipher] doFinal() alg=" + this.getAlgorithm());
                var out = this.doFinal();
                dump("out", out);
                return out;
            };
        } catch (e) {}
        try {
            Cipher.update.overload("[B").implementation = function (input) {
                console.log("[Cipher] update(input) alg=" + this.getAlgorithm());
                dump("in ", input);
                var out = this.update(input);
                dump("out", out);
                return out;
            };
        } catch (e) {}

        console.log("[+] crypto-trace: Cipher hooked");
    } catch (err) {
        console.log("[-] crypto-trace: Cipher not hooked -> " + err);
    }

    // --- javax.crypto.spec.SecretKeySpec ---
    try {
        var SecretKeySpec = Java.use("javax.crypto.spec.SecretKeySpec");
        SecretKeySpec.$init.overload("[B", "java.lang.String").implementation = function (keyBytes, alg) {
            console.log("[SecretKeySpec] new(alg=\"" + alg + "\")");
            dump("key", keyBytes);
            return this.$init(keyBytes, alg);
        };
        try {
            SecretKeySpec.$init.overload("[B", "int", "int", "java.lang.String").implementation = function (keyBytes, off, len, alg) {
                console.log("[SecretKeySpec] new(alg=\"" + alg + "\", off=" + off + ", len=" + len + ")");
                dump("key", keyBytes);
                return this.$init(keyBytes, off, len, alg);
            };
        } catch (e) {}
        console.log("[+] crypto-trace: SecretKeySpec hooked");
    } catch (err) {
        console.log("[-] crypto-trace: SecretKeySpec not hooked -> " + err);
    }

    // --- javax.crypto.spec.IvParameterSpec ---
    try {
        var IvParameterSpec = Java.use("javax.crypto.spec.IvParameterSpec");
        IvParameterSpec.$init.overload("[B").implementation = function (iv) {
            console.log("[IvParameterSpec] new(iv)");
            dump("iv ", iv);
            return this.$init(iv);
        };
        try {
            IvParameterSpec.$init.overload("[B", "int", "int").implementation = function (iv, off, len) {
                console.log("[IvParameterSpec] new(iv, off=" + off + ", len=" + len + ")");
                dump("iv ", iv);
                return this.$init(iv, off, len);
            };
        } catch (e) {}
        console.log("[+] crypto-trace: IvParameterSpec hooked");
    } catch (err) {
        console.log("[-] crypto-trace: IvParameterSpec not hooked -> " + err);
    }

    // --- java.security.MessageDigest ---
    try {
        var MessageDigest = Java.use("java.security.MessageDigest");
        MessageDigest.getInstance.overload("java.lang.String").implementation = function (alg) {
            console.log("[MessageDigest] getInstance(\"" + alg + "\")");
            return this.getInstance(alg);
        };
        try {
            MessageDigest.digest.overload().implementation = function () {
                var out = this.digest();
                console.log("[MessageDigest] digest() alg=" + this.getAlgorithm());
                dump("hash", out);
                return out;
            };
        } catch (e) {}
        try {
            MessageDigest.digest.overload("[B").implementation = function (input) {
                console.log("[MessageDigest] digest(input) alg=" + this.getAlgorithm());
                dump("in  ", input);
                var out = this.digest(input);
                dump("hash", out);
                return out;
            };
        } catch (e) {}
        console.log("[+] crypto-trace: MessageDigest hooked");
    } catch (err) {
        console.log("[-] crypto-trace: MessageDigest not hooked -> " + err);
    }

    // --- javax.crypto.Mac ---
    try {
        var Mac = Java.use("javax.crypto.Mac");
        Mac.getInstance.overload("java.lang.String").implementation = function (alg) {
            console.log("[Mac] getInstance(\"" + alg + "\")");
            return this.getInstance(alg);
        };
        try {
            Mac.init.overload("java.security.Key").implementation = function (key) {
                console.log("[Mac] init(alg=" + this.getAlgorithm() + ")");
                return this.init(key);
            };
        } catch (e) {}
        try {
            Mac.doFinal.overload("[B").implementation = function (input) {
                console.log("[Mac] doFinal(input) alg=" + this.getAlgorithm());
                dump("in ", input);
                var out = this.doFinal(input);
                dump("out", out);
                return out;
            };
        } catch (e) {}
        try {
            Mac.doFinal.overload().implementation = function () {
                console.log("[Mac] doFinal() alg=" + this.getAlgorithm());
                var out = this.doFinal();
                dump("out", out);
                return out;
            };
        } catch (e) {}
        console.log("[+] crypto-trace: Mac hooked");
    } catch (err) {
        console.log("[-] crypto-trace: Mac not hooked -> " + err);
    }

    console.log("[*] crypto-trace: setup complete");
});
