# Keep the JS interface and WebView callbacks intact.
-keepclassmembers class * {
    @android.webkit.JavascriptInterface <methods>;
}
