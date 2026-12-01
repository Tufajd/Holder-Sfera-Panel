# Chaquopy and the app's own classes are reached from the manifest, the WebView
# JS bridge and the Python runtime, so keep them intact under R8.
-keep class com.tufajd.holdersfera.** { *; }
-keep class com.chaquo.python.** { *; }
-dontwarn com.chaquo.**

# Methods exposed to WebView JavaScript by name must not be renamed.
-keepclassmembers class * {
    @android.webkit.JavascriptInterface <methods>;
}
