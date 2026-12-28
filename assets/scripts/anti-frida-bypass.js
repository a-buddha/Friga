/**
 * @name Anti-Frida Detection Bypass (strstr)
 * @category Anti-Instrumentation
 * @platform android
 * @description Hooks libc strstr so that native anti-Frida checks scanning strings for "frida"/"xposed" return no match. Use when an app detects Frida/Xposed via native string scanning.
 * @source https://codeshare.frida.re
 * @author Frida codeshare community
 */

// Ported to Frida 17: legacy static module/memory lookups replaced with Process + NativePointer APIs.
try {
    const strstrPtr = Process.getModuleByName("libc.so").getExportByName("strstr");
    Interceptor.attach(strstrPtr, {

        onEnter: function(args) {

            this.haystack = args[0];
            this.needle = args[1];
            this.frida = Boolean(0);

            haystack = this.haystack.readUtf8String();
            needle = this.needle.readUtf8String();

            if (haystack.indexOf("frida") !== -1 || haystack.indexOf("xposed") !== -1) {
                this.frida = Boolean(1);
            }
        },

        onLeave: function(retval) {

            if (this.frida) {
                retval.replace(0);
            }
            return retval;
        }
    });
    console.log("[+] Anti-Frida bypass: hooked libc strstr");
} catch (err) {
    console.log("[-] Anti-Frida bypass: could not hook libc strstr -> " + err);
}
