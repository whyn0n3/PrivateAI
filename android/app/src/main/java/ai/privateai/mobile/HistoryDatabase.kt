package ai.privateai.mobile

import androidx.room.Dao
import androidx.room.Database
import androidx.room.Entity
import androidx.room.Insert
import androidx.room.OnConflictStrategy
import androidx.room.PrimaryKey
import androidx.room.Query
import androidx.room.RoomDatabase

@Entity(tableName = "history")
data class CachedEntry(@PrimaryKey val id: String, val ciphertext: String)

@Dao
interface HistoryDao {
    @Query("SELECT ciphertext FROM history WHERE id = :id") fun get(id: String): String?
    @Insert(onConflict = OnConflictStrategy.REPLACE) fun put(entry: CachedEntry)
    @Query("DELETE FROM history WHERE id = :id") fun remove(id: String)
    @Query("DELETE FROM history WHERE id NOT IN (:ids)") fun retain(ids: List<String>)
    @Query("DELETE FROM history") fun clear()
}

@Database(entities = [CachedEntry::class], version = 1, exportSchema = false)
abstract class HistoryDatabase : RoomDatabase() {
    abstract fun entries(): HistoryDao
}
