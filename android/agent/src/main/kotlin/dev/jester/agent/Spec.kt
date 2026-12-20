package dev.jester.agent

import java.util.concurrent.ConcurrentHashMap

class SpecError(message: String) : IllegalArgumentException(message)

/**
 * The shared /spec contract, bundled as resources under `jester-spec/` (see agent/build.gradle.kts).
 * The Android app reads the same files from the same jar; tests also see `jester-spec/fixtures/`.
 */
object Spec {
    private const val ROOT = "jester-spec/"
    private val json = ConcurrentHashMap<String, Any?>()
    private val text = ConcurrentHashMap<String, String>()

    /** Override where files come from (tests, or a spec directory on disk). */
    @Volatile
    var reader: (String) -> String? = { rel ->
        Spec::class.java.classLoader?.getResourceAsStream(ROOT + rel)?.use { it.readBytes().toString(Charsets.UTF_8) }
    }

    fun loadText(rel: String): String = text.getOrPut(rel) {
        reader(rel) ?: throw IllegalStateException("spec file not found: $rel")
    }

    fun loadJson(rel: String): Map<String, Any?> =
        json.getOrPut(rel) { Json.parse(loadText(rel)) }.asMap() ?: throw IllegalStateException("$rel is not an object")

    fun actions(): Map<String, Any?> = loadJson("actions.json").map("actions")

    fun platformActions(platform: String): List<String> =
        actions().filter { (_, a) -> platform in (a.asMap()?.strings("platforms") ?: emptyList()) }.keys.toList()

    fun riskRules(): Map<String, Any?> = loadJson("risk-rules.json")
    fun catalog(): Map<String, Any?> = loadJson("models/catalog.json")

    fun validate(name: String, doc: Any?) {
        val schema = loadJson("schema/$name.schema.json")
        val err = SchemaValidator(schema).check(doc, schema, "data")
        if (err != null) throw SpecError("$name: $err")
    }
}

/**
 * Enough of JSON Schema (draft-07 / 2020-12 subset) for /spec/schema: type, enum, const, properties,
 * required, additionalProperties, propertyNames, items, min/maxItems, min/maxLength, minimum, maximum,
 * exclusiveMinimum, \$ref to #/definitions or #/\$defs, oneOf, anyOf, allOf, if/then.
 */
class SchemaValidator(private val root: Map<String, Any?>) {
    fun check(v: Any?, schema: Map<String, Any?>, path: String): String? {
        schema["\$ref"]?.let { ref -> return check(v, resolve(ref as String), path) }
        schema["type"]?.let { t ->
            val types = if (t is List<*>) t.map { it.toString() } else listOf(t.toString())
            if (types.none { isType(v, it) }) return "$path must be ${types.joinToString(" or ")}"
        }
        schema["enum"]?.let { e -> if ((e as List<*>).none { same(it, v) }) return "$path must be one of $e" }
        if ("const" in schema && !same(schema["const"], v)) return "$path must be ${schema["const"]}"
        if (v is String) {
            (schema["minLength"] as? Number)?.let { if (v.length < it.toInt()) return "$path must be longer than or equal to $it characters" }
            (schema["maxLength"] as? Number)?.let { if (v.length > it.toInt()) return "$path must be shorter than or equal to $it characters" }
        }
        if (v is Number && v !is Boolean) {
            val d = v.toDouble()
            (schema["minimum"] as? Number)?.let { if (d < it.toDouble()) return "$path must be bigger than or equal to $it" }
            (schema["maximum"] as? Number)?.let { if (d > it.toDouble()) return "$path must be smaller than or equal to $it" }
            (schema["exclusiveMinimum"] as? Number)?.let { if (d <= it.toDouble()) return "$path must be bigger than $it" }
        }
        if (v is List<*>) {
            (schema["minItems"] as? Number)?.let { if (v.size < it.toInt()) return "$path must contain at least $it items" }
            (schema["maxItems"] as? Number)?.let { if (v.size > it.toInt()) return "$path must contain less than or equal to $it items" }
            schema["items"].asMap()?.let { item ->
                v.forEachIndexed { i, x -> check(x, item, "$path[$i]")?.let { return it } }
            }
        }
        if (v is Map<*, *>) {
            @Suppress("UNCHECKED_CAST") val m = v as Map<String, Any?>
            schema["required"].asList()?.forEach { k -> if (k !in m) return "$path must contain ${schema["required"]} properties" }
            val props = schema["properties"].asMap() ?: emptyMap()
            for ((k, x) in m) {
                val ps = props[k].asMap()
                if (ps != null) check(x, ps, "$path.$k")?.let { return it }
                else when (val ap = schema["additionalProperties"]) {
                    false -> return "$path must not contain $k"
                    is Map<*, *> -> check(x, ap.asMap()!!, "$path.$k")?.let { return it }
                }
            }
            schema["propertyNames"].asMap()?.let { pn -> m.keys.forEach { k -> check(k, pn, "$path key")?.let { return "$path must not contain $k" } } }
        }
        schema["allOf"].asList()?.forEach { s -> check(v, s.asMap()!!, path)?.let { return it } }
        schema["anyOf"].asList()?.let { opts ->
            if (opts.none { check(v, it.asMap()!!, path) == null }) return "$path must match at least one definition"
        }
        schema["oneOf"].asList()?.let { opts ->
            val n = opts.count { check(v, it.asMap()!!, path) == null }
            if (n != 1) return "$path must match exactly one definition"
        }
        schema["if"].asMap()?.let { cond ->
            if (check(v, cond, path) == null) schema["then"].asMap()?.let { t -> check(v, t, path)?.let { return it } }
            else schema["else"].asMap()?.let { e -> check(v, e, path)?.let { return it } }
        }
        return null
    }

    private fun resolve(ref: String): Map<String, Any?> {
        require(ref.startsWith("#/")) { "only local refs are supported: $ref" }
        var cur: Any? = root
        for (part in ref.removePrefix("#/").split("/")) cur = cur.asMap()?.get(part)
        return cur.asMap() ?: throw SpecError("bad \$ref $ref")
    }

    private fun isType(v: Any?, t: String): Boolean = when (t) {
        "object" -> v is Map<*, *>
        "array" -> v is List<*>
        "string" -> v is String
        "boolean" -> v is Boolean
        "null" -> v == null
        "integer" -> (v is Long || v is Int) || (v is Double && v == Math.floor(v) && v.isFinite())
        "number" -> v is Number
        else -> true
    }

    private fun same(a: Any?, b: Any?): Boolean = when {
        a is Boolean || b is Boolean -> a == b
        a is Number && b is Number -> a.toDouble() == b.toDouble()
        else -> a == b
    }
}
