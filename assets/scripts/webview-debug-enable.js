/**
 * @name WebView Debugging Force-Enable
 * @category Debugging
 * @platform android
 * @description Forces WebView.setWebContentsDebuggingEnabled(true) on the main thread, hooks WebView constructors and the toggle so debugging stays on, and logs loadUrl calls. After running, inspect the app's WebViews live via chrome://inspect on a connected desktop Chrome.
 * @source Friga
 * @author Friga
 */

Java.perform(function () {

    // Flip the global flag on the main thread as early as possible.
    try {
        Java.scheduleOnMainThread(function () {
            try {
                var WebView = Java.use("android.webkit.WebView");
                WebView.setWebContentsDebuggingEnabled(true);
                console.log("[+] webview-debug: setWebContentsDebuggingEnabled(true) called on main thread");
            } catch (e) {
                console.log("[-] webview-debug: main-thread enable failed -> " + e);
            }
        });
    } catch (err) {
        console.log("[-] webview-debug: scheduleOnMainThread failed -> " + err);
    }

    // Force the toggle to true whenever the app calls it (even if it passes false).
    try {
        var WebView = Java.use("android.webkit.WebView");
        WebView.setWebContentsDebuggingEnabled.implementation = function (enabled) {
            console.log("[webview-debug] app called setWebContentsDebuggingEnabled(" + enabled + ") -> forcing true");
            return this.setWebContentsDebuggingEnabled(true);
        };
        console.log("[+] webview-debug: setWebContentsDebuggingEnabled hooked");
    } catch (err) {
        console.log("[-] webview-debug: toggle hook failed -> " + err);
    }

    // Enable debugging as each WebView is constructed.
    try {
        var WebViewCtor = Java.use("android.webkit.WebView");
        WebViewCtor.$init.overloads.forEach(function (ov) {
            try {
                ov.implementation = function () {
                    var ret = ov.apply(this, arguments);
                    try {
                        Java.use("android.webkit.WebView").setWebContentsDebuggingEnabled(true);
                        console.log("[webview-debug] WebView constructed -> debugging enabled");
                    } catch (e) {}
                    return ret;
                };
            } catch (e) {}
        });
        console.log("[+] webview-debug: WebView constructors hooked");
    } catch (err) {
        console.log("[-] webview-debug: constructor hook failed -> " + err);
    }

    // Log loadUrl calls so you can see what each WebView navigates to.
    try {
        var WV = Java.use("android.webkit.WebView");
        WV.loadUrl.overload("java.lang.String").implementation = function (url) {
            console.log("[webview-debug] loadUrl(\"" + url + "\")");
            return this.loadUrl(url);
        };
        try {
            WV.loadUrl.overload("java.lang.String", "java.util.Map").implementation = function (url, headers) {
                console.log("[webview-debug] loadUrl(\"" + url + "\", headers)");
                return this.loadUrl(url, headers);
            };
        } catch (e) {}
        console.log("[+] webview-debug: loadUrl hooked");
    } catch (err) {
        console.log("[-] webview-debug: loadUrl hook failed -> " + err);
    }

    console.log("[*] webview-debug: setup complete (inspect via chrome://inspect)");
});
