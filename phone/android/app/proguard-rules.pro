-dontwarn org.bouncycastle.**
-dontwarn org.conscrypt.**
-dontwarn org.openjsse.**
-dontwarn javax.naming.**
# ML Kit / Play services code scanner finds its parts by reflection; R8 must keep them
# (2026-11-19: Scan crashed with NPE in mlkit_code_scanner.zzny.<init> when stripped).
-keep class com.google.mlkit.** { *; }
-keep class com.google.android.gms.internal.mlkit_code_scanner.** { *; }
-keep class com.google.android.gms.internal.mlkit_common.** { *; }
-keep class * implements com.google.firebase.components.ComponentRegistrar { *; }

# sherpa-onnx (Piper voice): JNI finds these classes and fields by name
-keep class com.k2fsa.sherpa.onnx.** { *; }
