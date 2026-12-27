# Keep kotlinx.serialization & Retrofit DTOs
-keepattributes *Annotation*, InnerClasses
-dontnote kotlinx.serialization.SerializationKt
-keep,includedescriptorclasses class com.ultron.mobile.network.**$$serializer { *; }
-keepclassmembers class com.ultron.mobile.network.** {
    *** Companion;
}
