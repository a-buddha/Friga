/**
 * @name SharedPreferences Dump & Monitor
 * @category Storage
 * @platform android
 * @description Enumerates existing SharedPreferences instances on load and dumps their contents, then hooks Editor put-x / commit / apply writes and getString/getInt reads to log live access with the prefs file name. Use to find secrets, tokens and flags stored in app preferences.
 * @source Friga
 * @author Friga
 */

Java.perform(function () {

    function safeStr(v) {
        try {
            return v === null ? "(null)" : v.toString();
        } catch (e) {
            return "(unprintable)";
        }
    }

    // --- One-time dump of every live SharedPreferencesImpl instance ---
    try {
        Java.choose("android.app.SharedPreferencesImpl", {
            onMatch: function (instance) {
                try {
                    var all = instance.getAll();
                    console.log("[prefs-dump] ==== SharedPreferences instance ====");
                    var keys = all.keySet().toArray();
                    if (keys.length === 0) {
                        console.log("    (empty)");
                    }
                    for (var i = 0; i < keys.length; i++) {
                        var k = keys[i];
                        var val = all.get(k);
                        console.log("    " + safeStr(k) + " = " + safeStr(val));
                    }
                } catch (e) {
                    console.log("[prefs-dump] failed to read an instance -> " + e);
                }
            },
            onComplete: function () {
                console.log("[prefs-dump] initial enumeration complete");
            }
        });
    } catch (err) {
        console.log("[-] prefs-dump: Java.choose on SharedPreferencesImpl failed -> " + err);
    }

    // --- Hook reads on SharedPreferencesImpl ---
    try {
        var SPImpl = Java.use("android.app.SharedPreferencesImpl");
        var readMethods = ["getString", "getInt", "getLong", "getFloat", "getBoolean", "getStringSet"];
        readMethods.forEach(function (m) {
            try {
                var overloads = SPImpl[m].overloads;
                overloads.forEach(function (ov) {
                    ov.implementation = function () {
                        var key = arguments.length > 0 ? safeStr(arguments[0]) : "?";
                        var ret = ov.apply(this, arguments);
                        console.log("[prefs-read] " + m + "(\"" + key + "\") = " + safeStr(ret));
                        return ret;
                    };
                });
            } catch (e) {
                console.log("[-] prefs-dump: could not hook read " + m + " -> " + e);
            }
        });
        console.log("[+] prefs-dump: read hooks installed");
    } catch (err) {
        console.log("[-] prefs-dump: SharedPreferencesImpl read hooks failed -> " + err);
    }

    // --- Hook writes on SharedPreferencesImpl$EditorImpl ---
    try {
        var Editor = Java.use("android.app.SharedPreferencesImpl$EditorImpl");
        var putMethods = ["putString", "putInt", "putLong", "putFloat", "putBoolean", "putStringSet"];
        putMethods.forEach(function (m) {
            try {
                var overloads = Editor[m].overloads;
                overloads.forEach(function (ov) {
                    ov.implementation = function () {
                        var key = arguments.length > 0 ? safeStr(arguments[0]) : "?";
                        var val = arguments.length > 1 ? safeStr(arguments[1]) : "?";
                        console.log("[prefs-write] " + m + "(\"" + key + "\", " + val + ")");
                        return ov.apply(this, arguments);
                    };
                });
            } catch (e) {
                console.log("[-] prefs-dump: could not hook write " + m + " -> " + e);
            }
        });

        try {
            Editor.remove.implementation = function (key) {
                console.log("[prefs-write] remove(\"" + safeStr(key) + "\")");
                return this.remove(key);
            };
        } catch (e) {}
        try {
            Editor.clear.implementation = function () {
                console.log("[prefs-write] clear()");
                return this.clear();
            };
        } catch (e) {}
        try {
            Editor.commit.implementation = function () {
                var r = this.commit();
                console.log("[prefs-write] commit() -> " + r);
                return r;
            };
        } catch (e) {}
        try {
            Editor.apply.implementation = function () {
                console.log("[prefs-write] apply()");
                return this.apply();
            };
        } catch (e) {}

        console.log("[+] prefs-dump: write hooks installed");
    } catch (err) {
        console.log("[-] prefs-dump: EditorImpl write hooks failed -> " + err);
    }

    // --- Log which prefs file is being opened ---
    try {
        var ContextImpl = Java.use("android.app.ContextImpl");
        ContextImpl.getSharedPreferences.overload("java.lang.String", "int").implementation = function (name, mode) {
            console.log("[prefs-open] getSharedPreferences(\"" + safeStr(name) + "\", mode=" + mode + ")");
            return this.getSharedPreferences(name, mode);
        };
        console.log("[+] prefs-dump: getSharedPreferences hooked");
    } catch (err) {
        console.log("[-] prefs-dump: getSharedPreferences not hooked -> " + err);
    }

    console.log("[*] prefs-dump: setup complete");
});
