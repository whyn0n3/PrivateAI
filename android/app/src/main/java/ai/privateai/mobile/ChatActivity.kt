package ai.privateai.mobile

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.viewModels
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import android.app.Application
import androidx.lifecycle.AndroidViewModel
import kotlinx.coroutines.*
import okhttp3.*
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject
import java.util.concurrent.TimeUnit

data class Line(val role: String, val text: String)
data class Conversation(val id: String, val title: String)

class ChatState(application: Application) : AndroidViewModel(application) {
    private val vault = SessionVault(application)
    private val http = OkHttpClient.Builder().followRedirects(false).followSslRedirects(false)
        .readTimeout(150, TimeUnit.SECONDS).build()
    private var call: Call? = null
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private var task: Job? = null
    private var token = ""
    private var base = ""
    var online by mutableStateOf(false); private set
    var busy by mutableStateOf(false); private set
    var notice by mutableStateOf("Подключите свой сервер"); private set
    var chat by mutableStateOf<String?>(null); private set
    val lines = mutableStateListOf<Line>()
    val history = mutableStateListOf<Conversation>()

    init {
        vault.restore()?.let { (server, session) ->
            base = server; token = session; online = true; refresh()
        }
    }

    private fun clearSession() {
        vault.clear(); token = ""; online = false; chat = null; lines.clear(); history.clear()
    }

    private fun operation(block: suspend () -> Unit) {
        if (busy) return
        busy = true
        task = scope.launch {
            try { block() }
            catch (e: CancellationException) { throw e }
            catch (e: Exception) { notice = e.message ?: "Ошибка соединения" }
            finally { busy = false; call = null }
        }
    }

    private fun request(path: String, body: JSONObject? = null): Call {
        val builder = Request.Builder().url(base + path)
        if (token.isNotEmpty()) builder.header("Authorization", "Bearer $token")
        body?.let { builder.post(it.toString().toRequestBody("application/json".toMediaType())) }
        return http.newCall(builder.build()).also { call = it }
    }

    private suspend fun fetch(path: String, body: JSONObject? = null): String {
        val pending = request(path, body)
        val result = withContext(Dispatchers.IO) { pending.execute().use { it.code to it.body!!.string() } }
        if (result.first == 401) clearSession()
        check(result.first in 200..299) { "Сервер вернул HTTP ${result.first}" }
        return result.second
    }

    fun login(address: String, name: String, password: String) = operation {
        val url = address.trim().toHttpUrl()
        require(url.username.isEmpty() && url.password.isEmpty() && url.encodedPath == "/" && url.query == null && url.fragment == null) { "Нужен адрес сервера без пути" }
        require(url.isHttps || url.host in setOf("127.0.0.1", "10.0.2.2")) { "Нужен HTTPS" }
        base = url.toString().trimEnd('/')
        val result = JSONObject(fetch("/api/auth/login", JSONObject().put("name", name).put("password", password).put("device", "PrivateAI Android")))
        token = result.getString("access_token"); vault.save(base, token); online = true; notice = "Подключено"; loadHistory()
    }

    private suspend fun loadHistory() {
        val data = JSONArray(fetch("/api/chats"))
        history.clear()
        repeat(data.length()) { val row = data.getJSONObject(it); history.add(Conversation(row.getString("id"), row.getString("title"))) }
    }
    fun refresh() = operation { loadHistory(); notice = "История обновлена" }
    fun open(id: String) = operation {
        val rows = JSONArray(fetch("/api/chats/$id"))
        lines.clear(); repeat(rows.length()) { val m = rows.getJSONObject(it); lines.add(Line(m.getString("role"), m.getString("content"))) }
        chat = id; notice = "Диалог открыт"
    }
    fun newChat() { if (!busy) { chat = null; lines.clear(); notice = "Новый диалог" } }
    fun stop() { call?.cancel(); task?.cancel(); notice = "Остановлено · проверьте историю" }
    fun logout() = operation {
        fetch("/api/auth/logout", JSONObject()); clearSession(); notice = "Вы вышли"
    }
    fun send(text: String) = operation {
        val body = JSONObject().put("stream", true).put("messages", JSONArray().put(JSONObject().put("role", "user").put("content", text)))
        chat?.let { body.put("chat_id", it) }
        val pending = request("/v1/chat/completions", body)
        lines.add(Line("user", text)); lines.add(Line("assistant", "")); notice = "Ожидание ответа…"
        val chatId = withContext(Dispatchers.IO) {
            pending.execute().use { response ->
                check(response.isSuccessful) { "HTTP ${response.code}" }
                val source = response.body!!.source(); val output = StringBuilder()
                while (true) {
                    val event = source.readUtf8Line() ?: error("Ответ оборвался. Проверьте историю.")
                    if (event == "data: [DONE]") break
                    if (!event.startsWith("data: ")) continue
                    val chunk = JSONObject(event.substring(6)); check(!chunk.has("error")) { "Генерация прервана" }
                    val part = chunk.getJSONArray("choices").getJSONObject(0).getJSONObject("delta").optString("content", "")
                    if (part.isNotEmpty()) { output.append(part); withContext(Dispatchers.Main) { lines[lines.lastIndex] = Line("assistant", output.toString()) } }
                }
                response.header("X-Chat-ID") ?: error("Сервер не вернул ID диалога")
            }
        }
        chat = chatId; notice = "Ответ сохранён"; loadHistory()
    }
    override fun onCleared() { call?.cancel(); scope.cancel(); token = "" }
}

class ChatActivity : ComponentActivity() {
    private val state: ChatState by viewModels()
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent { Screen(state) }
    }
}

@Composable
private fun Screen(vm: ChatState) {
    var theme by remember { mutableIntStateOf(0) }
    var address by remember { mutableStateOf("") }; var name by remember { mutableStateOf("") }
    var password by remember { mutableStateOf("") }; var draft by remember { mutableStateOf("") }
    var showHistory by remember { mutableStateOf(false) }
    val colors = if (theme == 1) lightColorScheme(primary = Color(0xff5b21b6)) else darkColorScheme(
        background = if (theme == 2) Color.Black else Color(0xff080b12), surface = Color(0xff111827), primary = Color(0xffb99aff))
    MaterialTheme(colorScheme = colors) { Surface(color = colors.background, modifier = Modifier.fillMaxSize()) {
        Column(Modifier.safeDrawingPadding().imePadding().padding(18.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                Text("◈  PrivateAI", style = MaterialTheme.typography.headlineMedium)
                TextButton(onClick = { theme = (theme + 1) % 3 }) { Text(listOf("Тёмная", "Светлая", "OLED")[theme]) }
            }
            Text(vm.notice, color = colors.primary)
            if (vm.busy) LinearProgressIndicator(Modifier.fillMaxWidth())
            if (!vm.online) {
                OutlinedTextField(address, { address = it }, label = { Text("Адрес сервера") }, singleLine = true)
                OutlinedTextField(name, { name = it }, label = { Text("Имя пользователя") }, singleLine = true)
                OutlinedTextField(password, { password = it }, label = { Text("Пароль") }, singleLine = true, visualTransformation = PasswordVisualTransformation())
                Button(onClick = { vm.login(address, name, password); password = "" }, enabled = !vm.busy) { Text("Войти") }
            } else {
                Row { TextButton(onClick = { showHistory = !showHistory; if (showHistory) vm.refresh() }, enabled = !vm.busy) { Text("История") }
                    TextButton(onClick = { vm.newChat(); showHistory = false }, enabled = !vm.busy) { Text("Новый") }
                    TextButton(onClick = { vm.logout() }, enabled = !vm.busy) { Text("Выйти") } }
                if (showHistory) LazyColumn(Modifier.weight(1f)) { items(vm.history, key = { it.id }) { item ->
                    TextButton(onClick = { vm.open(item.id); showHistory = false }, enabled = !vm.busy) { Text(item.title) }
                } } else {
                    LazyColumn(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) { items(vm.lines) { line ->
                        Card(Modifier.fillMaxWidth()) { Column(Modifier.padding(14.dp)) { Text(if (line.role == "user") "Вы" else "PrivateAI", color = colors.primary); Text(line.text) } }
                    } }
                    OutlinedTextField(draft, { draft = it }, modifier = Modifier.fillMaxWidth(), label = { Text("Сообщение") }, maxLines = 5)
                    if (vm.busy) OutlinedButton(onClick = vm::stop) { Text("Остановить") } else Button(onClick = { vm.send(draft.trim()); draft = "" }, enabled = draft.isNotBlank()) { Text("Отправить") }
                }
            }
        }
    } }
}
