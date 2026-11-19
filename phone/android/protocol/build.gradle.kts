plugins {
    id("org.jetbrains.kotlin.jvm")
    application
}

kotlin { jvmToolchain(17) }

application { mainClass.set("kai.protocol.MainKt") }

dependencies {
    api("org.bouncycastle:bcprov-jdk18on:1.87")
    api("com.squareup.okhttp3:okhttp:5.5.1")
    api("com.google.code.gson:gson:2.15.0")
    testImplementation(kotlin("test"))
}

tasks.test { useJUnit() }
