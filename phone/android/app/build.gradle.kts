import java.net.URL
import java.security.MessageDigest

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.plugin.compose")
}

// Piper voice (Part 6). The files are big, so git does not hold them (see .gitignore): this block downloads
// them once from official sources when they are missing. The voice name is read from PIPER_VOICE in
// Voice.kt, so changing the voice is a one-line edit there. Needs a build without --offline the first time.
val sherpaVersion = "2.0.3"
val sherpaAarSha256 = "7744a3a8f08f017d59c2d8ed8d9b700345561f5abe9f4e06dc6eaef3a0b977b4"
// SHA-256 of the voice archive for Voice.PIPER_VOICE. Changing the voice means pinning its new hash here;
// a missing or wrong hash fails the build.
val piperVoiceSha256 = mapOf(
    "vits-piper-en_US-amy-medium" to "9a5d1fc497f85e8022b785bff5f8105203b1e33099ee6265203efc70b0cb0264",
)
val piperVoice: String = Regex("""PIPER_VOICE\s*=\s*"([^"]+)"""")
    .find(file("src/main/kotlin/kai/phone/Voice.kt").readText())!!.groupValues[1]

fun fetchOnce(url: String, to: File) {
    to.parentFile.mkdirs()
    val tmp = File(to.parentFile, to.name + ".part")
    logger.lifecycle("Downloading $url")
    URL(url).openStream().use { input -> tmp.outputStream().use { input.copyTo(it) } }
    tmp.renameTo(to)
}

val sherpaAar = file("libs/sherpa-onnx-$sherpaVersion.aar")
if (!sherpaAar.exists()) {
    fetchOnce("https://github.com/k2-fsa/sherpa-onnx/releases/download/v$sherpaVersion/sherpa-onnx-static-link-onnxruntime-$sherpaVersion.aar", sherpaAar)
    val sha = MessageDigest.getInstance("SHA-256").digest(sherpaAar.readBytes()).joinToString("") { "%02x".format(it) }
    if (sha != sherpaAarSha256) { sherpaAar.delete(); throw GradleException("sherpa-onnx AAR checksum mismatch: $sha") }
}
fun temporaryDir0(): File = layout.buildDirectory.get().asFile.also { it.mkdirs() }
val voiceDir = file("src/main/assets/$piperVoice")
if (!voiceDir.exists()) {
    val tar = File(temporaryDir0(), "$piperVoice.tar.bz2")
    fetchOnce("https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/$piperVoice.tar.bz2", tar)
    val digest = MessageDigest.getInstance("SHA-256")
    tar.inputStream().use { i -> val buf = ByteArray(1 shl 16); while (true) { val n = i.read(buf); if (n < 0) break; digest.update(buf, 0, n) } }
    val got = digest.digest().joinToString("") { "%02x".format(it) }
    val want = piperVoiceSha256[piperVoice]
    if (got != want) { tar.delete(); throw GradleException("Piper voice archive checksum mismatch for $piperVoice: got $got, pinned ${want ?: "none"}") }
    val ok = ProcessBuilder("tar", "xjf", tar.absolutePath, "-C", file("src/main/assets").also { it.mkdirs() }.absolutePath)
        .inheritIO().start().waitFor() == 0
    tar.delete()
    if (!ok || !voiceDir.exists()) throw GradleException("Could not unpack the Piper voice $piperVoice")
}

// Piper en_US needs only en_dict plus the shared phoneme files. The other 112 language dictionaries are
// about 17 MB, so they are deleted from the unpacked voice before packaging. Safe to repeat.
file("src/main/assets/$piperVoice/espeak-ng-data").listFiles { f -> f.name.endsWith("_dict") && f.name != "en_dict" }
    ?.forEach { it.delete() }

android {
    namespace = "kai.phone"
    compileSdk = 37
    defaultConfig {
        applicationId = "kai.phone"
        minSdk = 30
        targetSdk = 37
        versionCode = 1
        versionName = "0.1"
        ndk { abiFilters += "arm64-v8a" }  // his phone is arm64; drops 3 other copies of the voice engine
    }
    androidResources { noCompress += listOf("onnx") }
    buildTypes {
        // Shrink the debug build too: the plan wants the debug APK under 15 MB.
        debug {
            isMinifyEnabled = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
        }
    }
    buildFeatures { compose = true }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    packaging {
        resources.excludes += "/META-INF/{AL2.0,LGPL2.1}"
        jniLibs.useLegacyPackaging = true
    }
}

dependencies {
    implementation(project(":protocol"))
    implementation(files("libs/sherpa-onnx-$sherpaVersion.aar"))  // official k2-fsa release, fetched above
    implementation(platform("androidx.compose:compose-bom:2026.09.00"))
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.activity:activity-compose:1.13.0")
    implementation("androidx.core:core-ktx:1.19.1")
    implementation("androidx.lifecycle:lifecycle-runtime-ktx:2.11.0")
    implementation("androidx.fragment:fragment:1.9.1")
    implementation("androidx.biometric:biometric:1.1.0")
    implementation("com.google.android.gms:play-services-code-scanner:16.1.0")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.11.0")
    testImplementation("junit:junit:4.13.2")
}
