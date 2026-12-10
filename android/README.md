# Sanctum VTOP — Android companion

A small WebView app that opens **VTOP on your own phone**, where you log in yourself (so VTOP shows
its simple picture CAPTCHA, not the data-centre reCAPTCHA), and sends the page you are on into your
Sanctum account with one tap.

It is the honest, VITals-style design: the login happens on your device against VTOP's own page — no
automation, no CAPTCHA solving, no bypass. Your **VTOP password is typed only into VTOP's page**, never
into this app or Sanctum. The app reaches your Sanctum account with a revocable **import key** (not a
password), which can only import academic tables.

## How it works

1. In Sanctum (web): **VTOP → Permissions → Android app → Create an import key.** Copy the pairing code.
2. In the app: paste the pairing code (or the address + key), tap **Save and open VTOP**.
3. Log in to VTOP in the app as you normally would, including the CAPTCHA.
4. Open a page — Time Table, Attendance, Marks, Exam Schedule or Grades — and tap **Sync this page**.
5. The app reads the tables on that page and posts them to Sanctum. Non-conflicting rows are applied;
   anything that clashes with your own entries waits for review on the website.

Nothing is auto-solved and nothing runs in the background: each page is one deliberate tap. The import
key is stored on the device in AES-256 `EncryptedSharedPreferences`; **Key → Disconnect** erases it.

## Getting the APK (no local Android SDK needed)

The repository has a GitHub Actions workflow (`.github/workflows/android.yml`) that builds a real,
installable debug APK on GitHub's runners:

1. Push this project (the `android/` folder) to GitHub — it runs automatically — or open the
   **Actions** tab, choose **Build Android APK**, and **Run workflow**.
2. When it finishes, open the run and download the **sanctum-vtop-debug-apk** artifact.
3. Unzip it, copy `app-debug.apk` to your phone, and install it (allow "install from this source").

A debug APK is signed with Android's debug key — fine for your own use. For a Play-Store build you would
add a release signing config.

## Building locally (optional)

With Android Studio: open the `android/` folder and press Run; the IDE provisions the SDK and Gradle
wrapper for you. From the command line, with the Android SDK installed and `ANDROID_HOME` set:

```
cd android
gradle wrapper --gradle-version 8.7   # first time, to create ./gradlew
./gradlew assembleDebug
```

The APK is written to `android/app/build/outputs/apk/debug/app-debug.apk`.

## Status

Built and ready to compile via CI. The capture/parse pipeline it feeds is the same, tested server-side
code the website uses. It has **not** been run against the live VTOP portal from here (the build
environment cannot reach VTOP), so the first real sync on your phone is its first live test. If a page
imports nothing, the website's paste import remains available as a fallback.
