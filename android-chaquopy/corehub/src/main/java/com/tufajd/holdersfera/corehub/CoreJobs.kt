package com.tufajd.holdersfera.corehub

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject
import java.io.BufferedInputStream
import java.io.BufferedOutputStream
import java.io.File
import java.io.FileInputStream
import java.io.FileOutputStream
import java.util.UUID
import java.util.concurrent.ConcurrentHashMap
import java.util.zip.ZipEntry
import java.util.zip.ZipInputStream
import java.util.zip.ZipOutputStream

data class CoreJob(
    val id: String,
    val kind: String,
    val requestJson: String,
    val state: String,
    val progress: Int,
    val message: String,
    val error: String?,
    val inputId: String?,
    val output: String?,
    val created: Long,
    val updated: Long,
)

object CoreJobs {
    private val jobs = ConcurrentHashMap<String, CoreJob>()
    private var loaded = false
    private val lock = Any()
    private val idPattern = Regex("^[A-Za-z0-9_-]{1,80}$")

    fun start(context: Context, jobJson: String): String {
        ensureLoaded(context)
        val request = JSONObject(jobJson)
        val kind = request.optString("kind", "tdata_write")
        var id = request.optString("id", "")
        if (id.isBlank()) {
            id = UUID.randomUUID().toString()
        }
        if (!idPattern.matches(id)) {
            return JSONObject().put("ok", false).put("error", "bad_job_id").toString()
        }
        val inputId = request.optString("inputId", "").ifBlank { null }
        if (inputId != null && !idPattern.matches(inputId)) {
            return JSONObject().put("ok", false).put("error", "bad_input_id").toString()
        }
        val error = when (kind) {
            "tdata_write" -> if (request.optJSONArray("accounts") == null) {
                "accounts_required"
            } else {
                null
            }
            "tdata_read" -> if (inputId == null) "input_required" else null
            else -> "unsupported_kind"
        }
        if (error != null) {
            return JSONObject().put("ok", false).put("error", error).toString()
        }
        val now = System.currentTimeMillis()
        val job = CoreJob(
            id = id,
            kind = kind,
            requestJson = request.toString(),
            state = "queued",
            progress = 0,
            message = "В очереди",
            error = null,
            inputId = inputId,
            output = null,
            created = now,
            updated = now,
        )
        jobs[id] = job
        persist(context)
        return try {
            CoreService.start(context, id)
            JSONObject().put("ok", true).put("id", id).toString()
        } catch (error: Throwable) {
            update(
                context,
                id,
                state = "failed",
                progress = 100,
                message = "Ошибка",
                error = error.message ?: "service start failed",
            )
            JSONObject().put("ok", false).put("error", "service_start_failed").put("id", id).toString()
        }
    }

    fun status(context: Context, id: String): String {
        ensureLoaded(context)
        val job = jobs[id]
            ?: return JSONObject().put("ok", false).put("error", "job_not_found").toString()
        val result = jobToJson(job)
        val output = job.output?.let { File(it) }
        result.put("output_ready", output?.isFile == true)
        result.put("output_size", if (output?.isFile == true) output.length() else 0L)
        result.put("output_name", outputName(job.kind))
        return result.put("ok", true).toString()
    }

    fun delete(context: Context, id: String): String {
        ensureLoaded(context)
        val job = jobs.remove(id)
            ?: return JSONObject().put("ok", false).put("error", "job_not_found").toString()
        job.output?.let { File(it).delete() }
        job.inputId?.let { inputFile(context, it).delete() }
        deleteRecursive(File(context.filesDir, "work/$id"))
        persist(context)
        return JSONObject().put("ok", true).toString()
    }

    fun run(context: Context, id: String) {
        ensureLoaded(context)
        val job = jobs[id] ?: return
        update(context, id, state = "running", progress = 6, message = "Читаем задачу")
        try {
            val request = JSONObject(job.requestJson)
            when (job.kind) {
                "tdata_write" -> runWrite(context, job, request)
                "tdata_read" -> runRead(context, job, request)
                else -> throw IllegalArgumentException("unsupported job")
            }
        } catch (error: Throwable) {
            update(
                context,
                id,
                state = "failed",
                progress = 100,
                message = "Ошибка",
                error = error.message ?: "unknown error",
            )
        }
    }

    private fun runWrite(context: Context, job: CoreJob, request: JSONObject) {
        val work = File(context.filesDir, "work/${job.id}")
        deleteRecursive(work)
        val tdataDir = File(work, "tdata")
        if (!tdataDir.mkdirs()) {
            throw IllegalStateException("cannot create work directory")
        }
        val nativeRequest = JSONObject()
            .put("out_dir", tdataDir.absolutePath)
            .put("passcode", request.optString("passcode", ""))
            .put("active_index", request.optInt("active_index", 0))
            .put("accounts", request.getJSONArray("accounts"))
        update(context, job.id, state = "running", progress = 24, message = "Пишем tdata")
        val raw = NativeCore.writeTdata(nativeRequest.toString())
        val result = JSONObject(raw)
        if (!result.optBoolean("ok")) {
            throw IllegalStateException(result.optString("error", "native write failed"))
        }
        update(context, job.id, state = "running", progress = 82, message = "Упаковываем архив")
        val output = outputFile(context, job.id)
        output.parentFile?.mkdirs()
        zipDirectory(tdataDir, output, prefix = "tdata/")
        update(
            context,
            job.id,
            state = "done",
            progress = 100,
            message = "tdata готов",
            output = output.absolutePath,
        )
    }

    private fun runRead(context: Context, job: CoreJob, request: JSONObject) {
        val inputId = job.inputId ?: throw IllegalArgumentException("input missing")
        val input = inputFile(context, inputId)
        if (!input.isFile) {
            throw IllegalArgumentException("input file missing")
        }
        val work = File(context.filesDir, "work/${job.id}")
        deleteRecursive(work)
        val tdataDir = File(work, "tdata")
        if (!tdataDir.mkdirs()) {
            throw IllegalStateException("cannot create work directory")
        }
        update(context, job.id, state = "running", progress = 28, message = "Распаковываем tdata")
        unzip(input, tdataDir)
        val nested = File(tdataDir, "tdata")
        val loadDir = if (
            File(nested, "key_data").isFile || File(nested, "key_datas").isFile
        ) {
            nested
        } else {
            tdataDir
        }
        update(context, job.id, state = "running", progress = 58, message = "Читаем tdata")
        val nativeRequest = JSONObject()
            .put("dir", loadDir.absolutePath)
            .put("passcode", request.optString("passcode", ""))
        val raw = NativeCore.readTdata(nativeRequest.toString())
        val result = JSONObject(raw)
        if (!result.optBoolean("ok")) {
            throw IllegalStateException(result.optString("error", "native read failed"))
        }
        val resultDir = File(work, "result")
        if (!resultDir.mkdirs()) {
            throw IllegalStateException("cannot create result directory")
        }
        File(resultDir, "result.json").writeText(raw, Charsets.UTF_8)
        update(context, job.id, state = "running", progress = 84, message = "Упаковываем результат")
        val output = outputFile(context, job.id)
        output.parentFile?.mkdirs()
        zipDirectory(resultDir, output)
        update(
            context,
            job.id,
            state = "done",
            progress = 100,
            message = "Готово",
            output = output.absolutePath,
        )
    }

    fun inputFile(context: Context, id: String): File {
        require(idPattern.matches(id)) { "bad input id" }
        return File(context.filesDir, "inputs/$id")
    }

    fun resultFile(context: Context, id: String): File {
        require(idPattern.matches(id)) { "bad job id" }
        return File(context.filesDir, "outputs/$id.zip")
    }

    fun job(context: Context, id: String): CoreJob? {
        ensureLoaded(context)
        return jobs[id]
    }

    fun fail(context: Context, id: String, error: String) {
        update(context, id, state = "failed", progress = 100, message = "Ошибка", error = error)
    }

    fun newInputId(): String = UUID.randomUUID().toString()

    private fun outputFile(context: Context, id: String): File =
        File(context.filesDir, "outputs/$id.zip")

    private fun outputName(kind: String): String =
        if (kind == "tdata_read") "result.zip" else "tdata.zip"

    private fun update(
        context: Context,
        id: String,
        state: String? = null,
        progress: Int? = null,
        message: String? = null,
        error: String? = null,
        output: String? = null,
    ) {
        val current = jobs[id] ?: return
        val next = current.copy(
            state = state ?: current.state,
            progress = progress ?: current.progress,
            message = message ?: current.message,
            error = error ?: current.error,
            output = output ?: current.output,
            updated = System.currentTimeMillis(),
        )
        jobs[id] = next
        persist(context)
    }

    @Synchronized
    private fun ensureLoaded(context: Context) {
        if (loaded) {
            return
        }
        loaded = true
        val file = stateFile(context)
        if (!file.isFile) {
            return
        }
        try {
            val array = JSONArray(file.readText(Charsets.UTF_8))
            for (index in 0 until array.length()) {
                val objectValue = array.optJSONObject(index) ?: continue
                val job = jobFromJson(objectValue)
                jobs[job.id] = if (job.state == "running" || job.state == "queued") {
                    job.copy(
                        state = "failed",
                        progress = 100,
                        message = "Прервано",
                        error = "hub restarted",
                        updated = System.currentTimeMillis(),
                    )
                } else {
                    job
                }
            }
            persist(context)
        } catch (_: Exception) {
        }
    }

    @Synchronized
    private fun persist(context: Context) {
        val array = JSONArray()
        jobs.values.sortedByDescending { it.created }.forEach { array.put(jobToJson(it)) }
        val target = stateFile(context)
        val temp = File(target.parentFile, "${target.name}.tmp")
        try {
            temp.writeText(array.toString(), Charsets.UTF_8)
            if (!temp.renameTo(target)) {
                temp.copyTo(target, overwrite = true)
                temp.delete()
            }
        } catch (_: Exception) {
        }
    }

    private fun stateFile(context: Context): File = File(context.filesDir, "jobs.json")

    private fun jobToJson(job: CoreJob): JSONObject {
        return JSONObject()
            .put("id", job.id)
            .put("kind", job.kind)
            .put("request", job.requestJson)
            .put("state", job.state)
            .put("progress", job.progress)
            .put("message", job.message)
            .put("error", job.error ?: JSONObject.NULL)
            .put("inputId", job.inputId ?: JSONObject.NULL)
            .put("output", job.output ?: JSONObject.NULL)
            .put("output_name", outputName(job.kind))
            .put("created", job.created)
            .put("updated", job.updated)
    }

    private fun jobFromJson(value: JSONObject): CoreJob {
        return CoreJob(
            id = value.getString("id"),
            kind = value.optString("kind", "tdata_write"),
            requestJson = value.optString("request", "{}"),
            state = value.optString("state", "failed"),
            progress = value.optInt("progress", 0),
            message = value.optString("message", ""),
            error = value.optString("error", "").ifBlank { null },
            inputId = value.optString("inputId", "").ifBlank { null },
            output = value.optString("output", "").ifBlank { null },
            created = value.optLong("created", System.currentTimeMillis()),
            updated = value.optLong("updated", System.currentTimeMillis()),
        )
    }

    private fun zipDirectory(source: File, target: File, prefix: String = "") {
        target.parentFile?.mkdirs()
        ZipOutputStream(BufferedOutputStream(FileOutputStream(target))).use { zip ->
            source.walkTopDown().filter { it.isFile }.forEach { file ->
                val relative = file.relativeTo(source).invariantSeparatorsPath
                zip.putNextEntry(ZipEntry(prefix + relative))
                FileInputStream(file).use { input -> input.copyTo(zip) }
                zip.closeEntry()
            }
        }
    }

    private fun unzip(source: File, target: File) {
        val root = target.canonicalFile
        ZipInputStream(BufferedInputStream(FileInputStream(source))).use { zip ->
            while (true) {
                val entry = zip.nextEntry ?: break
                val output = File(root, entry.name).canonicalFile
                if (!output.path.startsWith(root.path + File.separator)) {
                    throw SecurityException("bad zip entry")
                }
                if (entry.isDirectory) {
                    output.mkdirs()
                } else {
                    output.parentFile?.mkdirs()
                    FileOutputStream(output).use { stream -> zip.copyTo(stream) }
                }
                zip.closeEntry()
            }
        }
    }

    private fun deleteRecursive(file: File) {
        if (file.isDirectory) {
            file.listFiles()?.forEach { deleteRecursive(it) }
        }
        file.delete()
    }
}
