package dev.jester.agent

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue
import okhttp3.OkHttpClient
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer

class UpdatesTest {
    private fun ask(body: String, have: String, code: Int = 200): Pair<String, String> = MockWebServer().use { s ->
        s.enqueue(MockResponse().setResponseCode(code).setBody(body))
        Updates.check(OkHttpClient(), have, s.url("/latest").toString())
    }

    @Test fun tellsAndLinksToOurPage() {
        val (text, page) = ask("""{"tag_name":"v0.10.0","html_url":"https://evil.example"}""", "0.9.9")
        assertEquals("Jester 0.10.0 is out. You have 0.9.9.", text)
        assertEquals("https://github.com/Projectmonetspace/Jester/releases/tag/v0.10.0", page)
        listOf("0.6.0", "0.6.0-dev", "0.7.0").forEach { assertEquals("", ask("""{"tag_name":"v0.6.0"}""", it).second) }
    }

    @Test fun noAnswerIsTold() {
        listOf(ask("""{"tag_name":"nightly"}""", "0.5.0"), ask("[]", "0.5.0"), ask("no", "0.5.0"), ask("{}", "0.5.0", 403),
            ask("""{"tag_name":"v0.6.0/../../evil"}""", "0.5.0"), Updates.check(OkHttpClient(), "0.5.0", "http://127.0.0.1:9/"))
            .forEach { (text, page) -> assertTrue("Couldn't" in text); assertEquals("", page) }
    }
}
