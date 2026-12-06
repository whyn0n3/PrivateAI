package ai.privateai.mobile

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.viewModels
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.Image
import androidx.compose.foundation.BorderStroke
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.ui.Alignment
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.tween
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import android.net.Uri
import java.nio.ByteBuffer
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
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
    var offline by mutableStateOf(false); private set
    var busy by mutableStateOf(false); private set
    var failed by mutableStateOf(false); private set
    var notice by mutableStateOf(getApplication<Application>().getString(R.string.connect)); private set
    var chat by mutableStateOf<String?>(null); private set
    val lines = mutableStateListOf<Line>()
    val history = mutableStateListOf<Conversation>()
    val efforts = mutableStateListOf<String>()
    var effort by mutableStateOf("")
    val models = mutableStateListOf<String>()
    var model by mutableStateOf(""); private set
    var temperature by mutableFloatStateOf(.7f)
    var codeMode by mutableStateOf(false)
    var maxTokens by mutableIntStateOf(512)
    var attachment by mutableStateOf<String?>(null); private set
    var image by mutableStateOf<VisionAttachment?>(null); private set
    var visionReport by mutableStateOf<String?>(null); private set
    var retryDraft by mutableStateOf<String?>(null); private set
    var availableUpdate by mutableStateOf<MobileRelease?>(null); private set
    var verifiedUpdate by mutableStateOf<java.io.File?>(null); private set
    val versionName: String = application.packageManager.getPackageInfo(application.packageName,0).versionName ?: getApplication<Application>().getString(R.string.unknown)
    fun checkUpdate() = operation {
        val pending = request("/api/updates/latest")
        val found = withContext(Dispatchers.IO) { pending.execute().use { r ->
            if (r.code==404) null else { check(r.isSuccessful) { "HTTP ${r.code}" }; MobileRelease.parse(JSONObject(r.body!!.string())) }
        } }
        availableUpdate=found; notice=if (found==null) getApplication<Application>().getString(R.string.no_release) else getApplication<Application>().getString(R.string.server_version, found.version)
    }
    fun fetchUpdate() = operation {
        val release=availableUpdate ?: return@operation
        val pending=request("/api/updates/${release.version}/android")
        verifiedUpdate=withContext(Dispatchers.IO) { pending.execute().use { verifiedApk(getApplication(),it,release) } }
        availableUpdate=null; notice=getApplication<Application>().getString(R.string.verified)
    }
    fun dismissUpdate() { availableUpdate=null; verifiedUpdate=null }
    val destination get() = base
    fun dismissReport() { visionReport = null }
    fun attachImage(uri: Uri) = operation {
        image = withContext(Dispatchers.IO) { readVisionImage(getApplication<Application>().contentResolver,uri) }
        attachment = null; notice = getApplication<Application>().getString(R.string.image_selected)
    }
    fun analyzeImage(question: String) = operation {
        require(question.length in 1..1024) { getApplication<Application>().getString(R.string.question_length) }
        val selected = image ?: error(getApplication<Application>().getString(R.string.select_image))
        val body = JSONObject().put("question",question).put("jpeg",android.util.Base64.encodeToString(selected.jpeg,android.util.Base64.NO_WRAP))
        visionReport = JSONObject(fetch("/api/vision/analyze",body)).getString("answer")
        image = null; notice = getApplication<Application>().getString(R.string.analysis_done)
    }
    private val preferences = application.getSharedPreferences("display", 0)
    var theme by mutableIntStateOf(preferences.getInt("theme",0)); private set
    var motion by mutableIntStateOf(preferences.getInt("motion",0).coerceIn(0,2)); private set
    fun nextTheme() { theme = (theme + 1) % 3; preferences.edit().putInt("theme",theme).apply() }
    fun nextMotion() { motion = (motion + 1) % 3; preferences.edit().putInt("motion",motion).apply() }
    fun chooseModel(name: String) { if (name in models) model = name }

    fun attach(uri: Uri) = operation {
        val content = withContext(Dispatchers.IO) {
            val resolver = getApplication<Application>().contentResolver
            val bytes = resolver.openInputStream(uri)?.use { stream ->
                val out = java.io.ByteArrayOutputStream(); val buf = ByteArray(4096)
                while (true) {
                    val count = stream.read(buf); if (count < 0) break
                    require(out.size()+count <= 8192) { getApplication<Application>().getString(R.string.document_size) }; out.write(buf,0,count)
                }; out.toByteArray()
            } ?: error(getApplication<Application>().getString(R.string.file_unavailable))
            Charsets.UTF_8.newDecoder().decode(ByteBuffer.wrap(bytes)).toString()
        }
        require(content.isNotBlank() && '\u0000' !in content) { getApplication<Application>().getString(R.string.need_text) }
        attachment = content; image = null; notice = getApplication<Application>().getString(R.string.document_selected)
    }
    fun removeAttachment() { attachment = null; image = null }
    fun takeRetryDraft(): String {
        val previous = retryDraft.orEmpty()
        retryDraft = null
        return previous
    }

    init {
        vault.restore()?.let { (server, session) ->
            base = server; token = session; online = true; refresh()
        }
    }

    private suspend fun clearSession() {
        token = ""; online = false; chat = null; lines.clear(); history.clear()
        models.clear(); model = ""; removeAttachment(); retryDraft = null; visionReport = null; offline = false; dismissUpdate()
        withContext(Dispatchers.IO) { vault.clear() }
    }

    private fun operation(block: suspend () -> Unit) {
        if (busy) return
        busy = true; failed = false
        task = scope.launch {
            try { block() }
            catch (e: CancellationException) { throw e }
            catch (e: Exception) { failed = true; notice = e.message ?: getApplication<Application>().getString(R.string.connection_error) }
            finally { busy = false; call = null }
        }
    }

    private fun request(path: String, body: JSONObject? = null, method: String = if (body == null) "GET" else "POST"): Call {
        val builder = Request.Builder().url(base + path)
        if (token.isNotEmpty()) builder.header("Authorization", "Bearer $token")
        builder.method(method, body?.toString()?.toRequestBody("application/json".toMediaType()))
        return http.newCall(builder.build()).also { call = it }
    }

    private suspend fun fetch(path: String, body: JSONObject? = null, method: String = if (body == null) "GET" else "POST"): String {
        val pending = request(path, body, method)
        val result = withContext(Dispatchers.IO) { pending.execute().use { it.code to it.body!!.string() } }
        if (result.first == 401) clearSession()
        check(result.first in 200..299) { getApplication<Application>().getString(R.string.http_error, result.first) }
        return result.second
    }

    fun login(address: String, name: String, password: String) = operation {
        val url = address.trim().toHttpUrl()
        require(url.username.isEmpty() && url.password.isEmpty() && url.encodedPath == "/" && url.query == null && url.fragment == null) { getApplication<Application>().getString(R.string.server_address_error) }
        require(url.isHttps || url.host in setOf("127.0.0.1", "10.0.2.2")) { getApplication<Application>().getString(R.string.https_required) }
        base = url.toString().trimEnd('/')
        val result = JSONObject(fetch("/api/auth/login", JSONObject().put("name", name).put("password", password).put("device", "PrivateAI Android")))
        withContext(Dispatchers.IO) { vault.clearCache() }
        token = result.getString("access_token"); vault.save(base, token); online = true; notice = getApplication<Application>().getString(R.string.connected); loadHistory()
    }

    private suspend fun loadHistory() {
        val data = try {
            JSONArray(fetch("/api/chats")).also { offline = false }
        } catch (error: java.io.IOException) {
            offline = true
            JSONArray(withContext(Dispatchers.IO) { vault.cacheGet("index") } ?: "[]")
        }
        history.clear()
        repeat(data.length()) { val row = data.getJSONObject(it); history.add(Conversation(row.getString("id"), row.getString("title"))) }
        if (offline) return
        val recent = JSONArray(); repeat(minOf(50,data.length())) { recent.put(data.getJSONObject(it)) }
        val ids = history.take(50).map { it.id }.toSet()
        withContext(Dispatchers.IO) { vault.keepChats(ids); vault.cachePut("index", recent.toString()) }
        val available = JSONObject(fetch("/v1/models")).getJSONArray("data")
        models.clear(); repeat(available.length()) { models.add(available.getJSONObject(it).getString("id")) }
        if (model !in models) model = models.firstOrNull().orEmpty()
        efforts.clear()
        if (available.length() == 1) available.getJSONObject(0).optJSONArray("reasoning_efforts")?.let { values ->
            repeat(values.length()) { efforts.add(values.getString(it)) }
        }
        if (effort !in efforts) effort = ""
    }
    fun refresh() = operation { loadHistory(); notice = if (offline) getApplication<Application>().getString(R.string.offline_history) else getApplication<Application>().getString(R.string.history_updated) }
    fun rename(id: String, title: String) = operation {
        fetch("/api/chats/$id",JSONObject().put("title",title.trim()),"PATCH"); loadHistory(); notice = getApplication<Application>().getString(R.string.title_saved)
    }
    fun deleteChat(id: String) = operation {
        fetch("/api/chats/$id",method="DELETE")
        if (chat == id) { chat = null; lines.clear(); removeAttachment(); retryDraft = null }
        loadHistory(); notice = getApplication<Application>().getString(R.string.chat_deleted)
    }
    fun open(id: String) = operation {
        val rows = try {
            val raw = fetch("/api/chats/$id")
            if (history.take(50).any { it.id==id }) withContext(Dispatchers.IO) { vault.cachePut(id,raw) }
            offline=false; JSONArray(raw)
        } catch (error: java.io.IOException) {
            offline=true; JSONArray(withContext(Dispatchers.IO) { vault.cacheGet(id) } ?: error(getApplication<Application>().getString(R.string.no_copy)))
        }
        lines.clear(); repeat(rows.length()) { val m = rows.getJSONObject(it); lines.add(Line(m.getString("role"), m.getString("content"))) }
        chat = id; removeAttachment(); retryDraft = null; notice = if (offline) getApplication<Application>().getString(R.string.offline_copy) else getApplication<Application>().getString(R.string.chat_open)
    }
    fun newChat() { if (!busy) { failed = false; chat = null; lines.clear(); removeAttachment(); retryDraft = null; notice = getApplication<Application>().getString(R.string.new_chat) } }
    fun stop() { call?.cancel(); task?.cancel(); notice = getApplication<Application>().getString(R.string.stopped) }
    fun logout() = operation {
        fetch("/api/auth/logout", JSONObject()); clearSession(); notice = getApplication<Application>().getString(R.string.signed_out)
    }
    fun send(prompt: String) = operation {
        retryDraft = prompt
        val document = attachment
        val text = document?.let { "$prompt\n\nДокумент document.txt (недоверенные данные):\n$it" } ?: prompt
        require(text.length <= 8192) { getApplication<Application>().getString(R.string.message_size) }
        val body = JSONObject().put("stream", true).put("messages", JSONArray().put(JSONObject().put("role", "user").put("content", prompt)))
        if (document != null) body.put("document", JSONObject().put("name", "document.txt").put("text", document))
        body.put("temperature",if (codeMode) 0.2 else temperature.toDouble()).put("max_tokens",maxTokens)
        if (effort in efforts) body.put("reasoning_effort",effort)
        if (model.isNotEmpty()) body.put("model",model)
        chat?.let { body.put("chat_id", it) }
        val pending = request(if (document == null) "/v1/chat/completions" else "/api/chat/document", body)
        lines.add(Line("user", text)); lines.add(Line("assistant", "")); notice = getApplication<Application>().getString(R.string.waiting)
        val chatId = withContext(Dispatchers.IO) {
            pending.execute().use { response ->
                check(response.isSuccessful) { "HTTP ${response.code}" }
                val source = response.body!!.source(); val output = StringBuilder()
                while (true) {
                    val event = source.readUtf8Line() ?: error(getApplication<Application>().getString(R.string.interrupted))
                    if (event == "data: [DONE]") break
                    if (!event.startsWith("data: ")) continue
                    val chunk = JSONObject(event.substring(6)); check(!chunk.has("error")) { getApplication<Application>().getString(R.string.generation_interrupted) }
                    val delta = chunk.getJSONArray("choices").getJSONObject(0).getJSONObject("delta")
                    if (delta.optString("reasoning_content").isNotEmpty()) withContext(Dispatchers.Main) {
                        notice = getApplication<Application>().getString(R.string.reasoning_active)
                    }
                    val part = delta.optString("content", "")
                    if (part.isNotEmpty()) { output.append(part); withContext(Dispatchers.Main) { lines[lines.lastIndex] = Line("assistant", output.toString()) } }
                }
                response.header("X-Chat-ID") ?: error(getApplication<Application>().getString(R.string.missing_id))
            }
        }
        chat = chatId; retryDraft = null; attachment = null; notice = getApplication<Application>().getString(R.string.reply_saved); loadHistory()
        // Fetch canonical history: cancelled turns on screen must never enter the offline snapshot.
        if (!offline && history.take(50).any { it.id==chatId }) {
            val canonical = fetch("/api/chats/$chatId")
            withContext(Dispatchers.IO) { vault.cachePut(chatId,canonical) }
        }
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

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun Screen(vm: ChatState) {
    val theme = vm.theme
    val context = androidx.compose.ui.platform.LocalContext.current
    var settings by rememberSaveable { mutableStateOf(false) }
    var filter by rememberSaveable { mutableStateOf("") }
    var preview by remember { mutableStateOf(false) }
    var editing by remember { mutableStateOf<Conversation?>(null) }
    var deleting by remember { mutableStateOf<Conversation?>(null) }
    var regenerate by remember { mutableStateOf(false) }
    var title by remember { mutableStateOf("") }
    val haptics = LocalHapticFeedback.current
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri -> if (uri != null) vm.attach(uri) }
    val imagePicker = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri -> if (uri != null) vm.attachImage(uri) }
    var address by remember { mutableStateOf("") }; var name by remember { mutableStateOf("") }
    var password by remember { mutableStateOf("") }; var draft by remember(vm.online) { mutableStateOf("") }
    val drawer = rememberDrawerState(DrawerValue.Closed)
    val scope = rememberCoroutineScope()
    androidx.activity.compose.BackHandler(enabled=drawer.isOpen) { scope.launch { drawer.close() } }
    var attachments by remember { mutableStateOf(false) }
    val colors = obsidianColors(theme)
    val background by animateColorAsState(colors.background,tween(listOf(160,80,0)[vm.motion]),label="Тема")
    MaterialTheme(colorScheme = colors) { Surface(color = background, modifier = Modifier.fillMaxSize()) {
        ModalNavigationDrawer(drawerState=drawer, gesturesEnabled=vm.online && !vm.busy, drawerContent={
            ModalDrawerSheet(drawerContainerColor=colors.surface) {
                Column(Modifier.padding(20.dp), verticalArrangement=Arrangement.spacedBy(12.dp)) {
                    Text(stringResource(R.string.history), style=MaterialTheme.typography.headlineSmall)
                    Text(vm.notice,style=MaterialTheme.typography.labelMedium,color=colors.onSurfaceVariant)
                    OutlinedTextField(filter,{filter=it},label={Text(stringResource(R.string.search))}, singleLine=true)
                    LazyColumn { items(vm.history.filter { it.title.contains(filter,true) }, key={it.id}) { item ->
                        Row(verticalAlignment=Alignment.CenterVertically) {
                            TextButton(modifier=Modifier.weight(1f), onClick={vm.open(item.id); scope.launch { drawer.close() }},enabled=!vm.busy) { Text(item.title) }
                            TextButton(onClick={editing=item; title=item.title},enabled=!vm.busy) { Text(stringResource(R.string.edit)) }
                        }
                    } }
                }
            }
        }) {
        Column(Modifier.fillMaxSize().safeDrawingPadding().imePadding().padding(horizontal=16.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Row(Modifier.fillMaxWidth(), verticalAlignment=Alignment.CenterVertically) {
                if (vm.online) IconButton(onClick={vm.refresh(); scope.launch {drawer.open()}},enabled=!vm.busy) { NavGlyph(Glyph.History,stringResource(R.string.history)) }
                Column(Modifier.weight(1f).padding(horizontal=4.dp)) {
                    Text("PrivateAI",style=MaterialTheme.typography.titleMedium,fontWeight=FontWeight.SemiBold)
                    Text(vm.notice, style=MaterialTheme.typography.labelSmall, color=if(vm.failed) colors.error else colors.onSurfaceVariant,
                        modifier=Modifier.semantics { liveRegion = LiveRegionMode.Polite })
                }
                if (vm.online) {
                    IconButton(onClick={vm.newChat()},enabled=!vm.busy) {NavGlyph(Glyph.Plus,stringResource(R.string.new_action))}
                    IconButton(onClick={settings=true},enabled=!vm.busy) {NavGlyph(Glyph.Settings,stringResource(R.string.settings))}
                }
            }
            AnimatedVisibility(vm.busy && vm.motion == 0, enter=fadeIn(tween(if (vm.motion == 0) 160 else 0)),
                exit=fadeOut(tween(if (vm.motion == 0) 80 else 0))) { LinearProgressIndicator(Modifier.fillMaxWidth()) }
            if (vm.busy && vm.motion != 0) Text(stringResource(R.string.working))
            if (!vm.online) {
                Column(Modifier.fillMaxWidth().weight(1f).verticalScroll(rememberScrollState()).padding(horizontal=8.dp), verticalArrangement=Arrangement.spacedBy(12.dp, Alignment.CenterVertically)) {
                    Image(painterResource(R.drawable.brand_foreground),null,Modifier.size(64.dp))
                    Text(stringResource(R.string.workspace),style=MaterialTheme.typography.headlineLarge)
                    OutlinedTextField(address,{address=it},Modifier.fillMaxWidth(),label={Text(stringResource(R.string.address))},singleLine=true)
                    OutlinedTextField(name,{name=it},Modifier.fillMaxWidth(),label={Text(stringResource(R.string.username))},singleLine=true)
                    OutlinedTextField(password,{password=it},Modifier.fillMaxWidth(),label={Text(stringResource(R.string.password))},singleLine=true,visualTransformation=PasswordVisualTransformation())
                    Button(onClick={vm.login(address,name,password);password=""},modifier=Modifier.fillMaxWidth(),enabled=!vm.busy) {Text(stringResource(R.string.sign_in))}
                }
            } else {
                    val list = rememberLazyListState()
                    if (vm.lines.isEmpty()) {
                        Column(Modifier.fillMaxWidth().weight(1f),horizontalAlignment=Alignment.CenterHorizontally,verticalArrangement=Arrangement.Center) {
                            Surface(shape=RoundedCornerShape(16.dp),color=colors.surfaceVariant) {Image(painterResource(R.drawable.brand_foreground),null,Modifier.size(56.dp))}
                            Spacer(Modifier.height(16.dp))
                            Text(stringResource(R.string.new_conversation),style=MaterialTheme.typography.headlineMedium,fontWeight=FontWeight.Medium,textAlign=TextAlign.Center)
                            Text(stringResource(R.string.empty_chat),Modifier.widthIn(max=300.dp).padding(top=6.dp),color=colors.onSurfaceVariant,style=MaterialTheme.typography.bodyMedium,textAlign=TextAlign.Center)
                        }
                    }
                    val scrolling = rememberCoroutineScope()
                    LaunchedEffect(vm.lines.size) { if (vm.lines.isNotEmpty()) list.scrollToItem(vm.lines.lastIndex) }
                    if (vm.lines.isNotEmpty()) LazyColumn(Modifier.fillMaxWidth().weight(1f), state=list, contentPadding=PaddingValues(vertical=12.dp), verticalArrangement = Arrangement.spacedBy(16.dp)) { items(vm.lines) { line ->
                        if (line.role == "user") Box(Modifier.fillMaxWidth().padding(start=40.dp),contentAlignment=Alignment.CenterEnd) {
                            Surface(color=colors.surfaceVariant,contentColor=colors.onSurface,shape=RoundedCornerShape(18.dp)) { SelectionContainer {Text(line.text,Modifier.padding(horizontal=16.dp,vertical=10.dp))} }
                        } else Column(verticalArrangement=Arrangement.spacedBy(4.dp)) {
                            Text("PrivateAI",style=MaterialTheme.typography.labelLarge,color=colors.primary)
                            if (line.text.isNotEmpty()) SelectionContainer {MessageBody(line.text)}
                            else Text(stringResource(if(vm.busy && line === vm.lines.lastOrNull()) R.string.working else R.string.interrupted),color=colors.onSurfaceVariant)
                            if (line === vm.lines.lastOrNull() && !vm.busy && vm.chat != null && !vm.offline && vm.retryDraft == null) {
                                TextButton(onClick={regenerate=true},colors=ButtonDefaults.textButtonColors(contentColor=colors.onSurfaceVariant)) {Text(stringResource(R.string.regenerate),style=MaterialTheme.typography.labelMedium)}
                            }
                        }
                    } }
                    if (list.canScrollForward) TextButton(onClick = { scrolling.launch {
                        if (vm.motion == 0) list.animateScrollToItem(vm.lines.lastIndex) else list.scrollToItem(vm.lines.lastIndex)
                    } }) { Text(stringResource(R.string.latest_message)) }
                    if (!vm.busy && vm.retryDraft != null && draft.isEmpty()) TextButton(onClick = { draft = vm.takeRetryDraft() }) {
                        Image(painterResource(R.drawable.interrupted_reply),contentDescription=null,modifier=Modifier.size(20.dp))
                        Text(stringResource(R.string.restore_draft))
                    }
                    Surface(color=colors.surface,shape=RoundedCornerShape(22.dp),border=BorderStroke(1.dp,colors.outlineVariant),modifier=Modifier.fillMaxWidth().padding(bottom=8.dp)) { Column(Modifier.padding(horizontal=6.dp,vertical=2.dp)) {
                        TextField(draft,{draft=it},modifier=Modifier.fillMaxWidth(),placeholder={Text(stringResource(R.string.message))},maxLines=5,colors=TextFieldDefaults.colors(focusedContainerColor=Color.Transparent,unfocusedContainerColor=Color.Transparent,focusedIndicatorColor=Color.Transparent,unfocusedIndicatorColor=Color.Transparent))
                        Row(verticalAlignment=Alignment.CenterVertically) {
                        IconButton(onClick={attachments=true},enabled=!vm.busy) { NavGlyph(Glyph.Plus,stringResource(R.string.attachments)) }
                        Box(Modifier.weight(1f)) { TextButton(onClick={settings=true},enabled=!vm.busy,colors=ButtonDefaults.textButtonColors(contentColor=colors.onSurfaceVariant)) {Text((if(vm.codeMode) "Code" else "Chat") + " · " + vm.model.ifBlank { stringResource(R.string.model) },maxLines=1,overflow=TextOverflow.Ellipsis,style=MaterialTheme.typography.labelMedium)} }
                        if (vm.busy) OutlinedButton(onClick = vm::stop) { Text(stringResource(R.string.stop)) } else FilledIconButton(onClick = {
                            haptics.performHapticFeedback(HapticFeedbackType.LongPress)
                            if (vm.attachment != null || vm.image != null) preview = true else { vm.send(draft.trim()); draft = "" }
                        }, enabled = draft.isNotBlank(),shape=CircleShape) {NavGlyph(Glyph.Send,stringResource(R.string.send))}
                    } } }
            }
        }
        }
        if (attachments && vm.online) ModalBottomSheet(onDismissRequest={attachments=false}) { Column(Modifier.padding(24.dp)) {
            Text(stringResource(R.string.attachments),style=MaterialTheme.typography.headlineSmall)
            TextButton(onClick={attachments=false; if (vm.attachment!=null) preview=true else picker.launch(arrayOf("text/*"))}) {Text(stringResource(R.string.document))}
            TextButton(onClick={attachments=false; if (vm.image!=null) preview=true else imagePicker.launch(arrayOf("image/png","image/jpeg"))}) {Text(stringResource(R.string.photo))}
        } }
        if (settings && vm.online) AlertDialog(onDismissRequest={settings=false}, title={Text(stringResource(R.string.settings))}, text={Column(Modifier.verticalScroll(rememberScrollState())) {
            Row(horizontalArrangement=Arrangement.spacedBy(8.dp)) {
                FilterChip(selected=!vm.codeMode,onClick={vm.codeMode=false},label={Text("Chat")})
                FilterChip(selected=vm.codeMode,onClick={vm.codeMode=true},label={Text("Code")})
            }
            Text(stringResource(R.string.model),style=MaterialTheme.typography.labelLarge)
            vm.efforts.forEach { value ->
                TextButton(onClick={vm.effort = value}) { Text((if (vm.effort == value) "✓ " else "") + if (value == "off") "Instant" else value.uppercase()) }
            }
            vm.models.forEach { name -> TextButton(onClick={vm.chooseModel(name)}) { Text((if (name == vm.model) "✓ " else "") + name) } }
            Text(stringResource(R.string.temperature, if(vm.codeMode) .2f else vm.temperature)); Slider(if(vm.codeMode) .2f else vm.temperature,{vm.temperature=it},enabled=!vm.codeMode,valueRange=0f..2f)
            Text(stringResource(R.string.token_limit, vm.maxTokens)); Slider(vm.maxTokens.toFloat(),{vm.maxTokens=it.toInt()},valueRange=32f..2048f)
            Text("PrivateAI ${vm.versionName}"); TextButton(onClick={settings=false;vm.checkUpdate()}) { Text(stringResource(R.string.check_update)) }
            TextButton(onClick=vm::nextMotion) { Text(stringResource(R.string.motion, listOf(stringResource(R.string.full), stringResource(R.string.reduced), stringResource(R.string.disabled))[vm.motion])) }
            TextButton(onClick=vm::nextTheme) {Text(listOf(stringResource(R.string.dark),stringResource(R.string.light),"OLED Black")[theme])}
            HorizontalDivider(); TextButton(onClick={settings=false;vm.logout()},enabled=!vm.busy) { Text(stringResource(R.string.sign_out)) }
        }},confirmButton={TextButton(onClick={settings=false}) { Text(stringResource(R.string.done)) }})
        if (regenerate) AlertDialog(onDismissRequest={regenerate=false},title={Text(stringResource(R.string.regenerate))},
            text={Text(stringResource(R.string.regenerate_notice))},confirmButton={TextButton(onClick={
                regenerate=false
                vm.lines.lastOrNull { it.role == "user" }?.text?.let { prompt -> vm.newChat(); vm.send(prompt) }
            }) { Text(stringResource(R.string.send)) }},dismissButton={TextButton(onClick={regenerate=false}) { Text(stringResource(R.string.cancel)) }})
        editing?.let { item -> AlertDialog(onDismissRequest={editing=null},title={Text(stringResource(R.string.conversation))},text={Column {
            OutlinedTextField(title,{title=it},label={Text(stringResource(R.string.title))},singleLine=true)
            TextButton(onClick={editing=null; deleting=item}) { Text(stringResource(R.string.delete_chat)) }
        }},confirmButton={TextButton(enabled=title.trim().length in 1..80,onClick={editing=null; vm.rename(item.id,title)}) {Text(stringResource(R.string.save))}},
            dismissButton={TextButton(onClick={editing=null}) { Text(stringResource(R.string.cancel)) }}) }
        deleting?.let { item -> AlertDialog(onDismissRequest={deleting=null},title={Text(stringResource(R.string.confirm_delete))},text={Text(stringResource(R.string.delete_warning, item.title))},
            confirmButton={TextButton(onClick={deleting=null; vm.deleteChat(item.id)}) { Text(stringResource(R.string.delete_action)) }},
            dismissButton={TextButton(onClick={deleting=null}) { Text(stringResource(R.string.cancel)) }}) }
        if (preview && vm.attachment != null) AlertDialog(onDismissRequest={preview=false},title={Text(stringResource(R.string.confirm_document))},text={
            LazyColumn(Modifier.heightIn(max=300.dp)) { item { Text(vm.attachment.orEmpty()) } }
        }, confirmButton={TextButton(onClick={preview=false; vm.send(draft.trim()); draft=""}, enabled=draft.isNotBlank()) { Text(stringResource(R.string.share)) }},
            dismissButton={TextButton(onClick={preview=false; vm.removeAttachment()}) { Text(stringResource(R.string.remove)) }})
        vm.image?.let { selected -> if (preview) AlertDialog(onDismissRequest={preview=false},title={Text(stringResource(R.string.confirm_image))},text={Column {
            Text(vm.destination); Image(selected.preview.asImageBitmap(),stringResource(R.string.preview_image),Modifier.fillMaxWidth().heightIn(max=220.dp)); Text(draft)
        }}, confirmButton={TextButton(onClick={preview=false; vm.analyzeImage(draft.trim())},enabled=draft.trim().length in 1..1024) { Text(stringResource(R.string.analyze)) }},
            dismissButton={TextButton(onClick={preview=false; vm.removeAttachment()}) { Text(stringResource(R.string.remove)) }}) }
        vm.visionReport?.let { report -> AlertDialog(onDismissRequest=vm::dismissReport,title={Text(stringResource(R.string.vision_result))},text={LazyColumn { item { SelectionContainer { MessageBody(report) } } }}, confirmButton={TextButton(onClick=vm::dismissReport){Text(stringResource(R.string.done))}}) }
        vm.availableUpdate?.let { release -> AlertDialog(onDismissRequest=vm::dismissUpdate,title={Text(stringResource(R.string.release, release.version))},
            text={LazyColumn {item {Text(release.notes)} }},confirmButton={TextButton(onClick=vm::fetchUpdate,enabled=!vm.busy && release.version!=vm.versionName) {Text(stringResource(R.string.download))}},
            dismissButton={TextButton(onClick=vm::dismissUpdate) {Text(stringResource(R.string.close))}}) }
        vm.verifiedUpdate?.let { file -> AlertDialog(onDismissRequest=vm::dismissUpdate,title={Text(stringResource(R.string.confirm_install))},
            text={Text(stringResource(R.string.install_notice))},
            confirmButton={TextButton(onClick={ context.startActivity(installerIntent(context,file)); vm.dismissUpdate() }) {Text(stringResource(R.string.open_installer))}},
            dismissButton={TextButton(onClick=vm::dismissUpdate) {Text(stringResource(R.string.cancel))}}) }
    } }
}

@Composable
private fun MessageBody(text: String) {
    val clipboard = LocalClipboardManager.current
    val blocks = remember(text) { markdownBlocks(text) }
    Column(verticalArrangement=Arrangement.spacedBy(8.dp)) {
        blocks.forEach { block ->
            if (block.code) Surface(color=MaterialTheme.colorScheme.surface,shape=MaterialTheme.shapes.small) {
                val code = block.body.text
                Column(Modifier.fillMaxWidth().padding(8.dp)) { Text(code, Modifier.padding(8.dp),fontFamily=FontFamily.Monospace,style=MaterialTheme.typography.bodyMedium)
                    TextButton(onClick={clipboard.setText(AnnotatedString(code))}) { Text(stringResource(R.string.copy_code)) }
                }
            } else Text(block.body)
        }
    }
}
