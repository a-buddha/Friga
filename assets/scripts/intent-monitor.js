/**
 * @name Intent & IPC Monitor
 * @category Debugging
 * @platform android
 * @description Logs Activity.startActivity/startActivityForResult, Context.startService and Context.sendBroadcast along with each Intent's action, component, data URI and extras (keys + values). Use to map an app's inter-component / IPC flows and spot exported-component attack surface.
 * @source Friga
 * @author Friga
 */

Java.perform(function () {

    function describeIntent(intent) {
        if (intent === null) return "(null intent)";
        var parts = [];
        try {
            var action = intent.getAction();
            if (action !== null) parts.push("action=" + action);
        } catch (e) {}
        try {
            var comp = intent.getComponent();
            if (comp !== null) parts.push("component=" + comp.flattenToShortString());
        } catch (e) {}
        try {
            var data = intent.getDataString();
            if (data !== null) parts.push("data=" + data);
        } catch (e) {}
        try {
            var type = intent.getType();
            if (type !== null) parts.push("type=" + type);
        } catch (e) {}
        return parts.length ? parts.join(", ") : "(no action/component/data)";
    }

    function dumpExtras(intent) {
        if (intent === null) return;
        try {
            var extras = intent.getExtras();
            if (extras === null) return;
            var keys = extras.keySet().toArray();
            if (keys.length === 0) return;
            console.log("    extras:");
            for (var i = 0; i < keys.length; i++) {
                var k = keys[i];
                var v;
                try {
                    v = extras.get(k);
                } catch (e) {
                    v = "(unreadable)";
                }
                console.log("      " + k + " = " + (v === null ? "(null)" : v));
            }
        } catch (e) {
            console.log("    extras: (failed to read -> " + e + ")");
        }
    }

    function logIntent(tag, intent) {
        console.log("[" + tag + "] " + describeIntent(intent));
        dumpExtras(intent);
    }

    // --- Activity.startActivity / startActivityForResult ---
    try {
        var Activity = Java.use("android.app.Activity");
        Activity.startActivity.overload("android.content.Intent").implementation = function (intent) {
            logIntent("startActivity", intent);
            return this.startActivity(intent);
        };
        try {
            Activity.startActivity.overload("android.content.Intent", "android.os.Bundle").implementation = function (intent, opts) {
                logIntent("startActivity", intent);
                return this.startActivity(intent, opts);
            };
        } catch (e) {}
        try {
            Activity.startActivityForResult.overload("android.content.Intent", "int").implementation = function (intent, req) {
                logIntent("startActivityForResult(req=" + req + ")", intent);
                return this.startActivityForResult(intent, req);
            };
        } catch (e) {}
        try {
            Activity.startActivityForResult.overload("android.content.Intent", "int", "android.os.Bundle").implementation = function (intent, req, opts) {
                logIntent("startActivityForResult(req=" + req + ")", intent);
                return this.startActivityForResult(intent, req, opts);
            };
        } catch (e) {}
        console.log("[+] intent-monitor: Activity.startActivity* hooked");
    } catch (err) {
        console.log("[-] intent-monitor: Activity hooks failed -> " + err);
    }

    // --- Context.startService / sendBroadcast (hook ContextWrapper to cover most callers) ---
    try {
        var ContextWrapper = Java.use("android.content.ContextWrapper");
        try {
            ContextWrapper.startService.implementation = function (intent) {
                logIntent("startService", intent);
                return this.startService(intent);
            };
        } catch (e) {
            console.log("[-] intent-monitor: startService not hooked -> " + e);
        }
        try {
            ContextWrapper.sendBroadcast.overload("android.content.Intent").implementation = function (intent) {
                logIntent("sendBroadcast", intent);
                return this.sendBroadcast(intent);
            };
        } catch (e) {}
        try {
            ContextWrapper.sendBroadcast.overload("android.content.Intent", "java.lang.String").implementation = function (intent, perm) {
                logIntent("sendBroadcast(perm=" + perm + ")", intent);
                return this.sendBroadcast(intent, perm);
            };
        } catch (e) {}
        console.log("[+] intent-monitor: ContextWrapper.startService/sendBroadcast hooked");
    } catch (err) {
        console.log("[-] intent-monitor: ContextWrapper hooks failed -> " + err);
    }

    console.log("[*] intent-monitor: setup complete");
});
