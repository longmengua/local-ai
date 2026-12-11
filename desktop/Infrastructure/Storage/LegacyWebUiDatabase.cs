using System.Runtime.InteropServices;

namespace LocalAI.Infrastructure.Storage;

internal static class LegacyWebUiDatabase
{
    public sealed record Chat(string Id, string? Title, string Json, long Updated);

    public static IEnumerable<Chat> Read(string path)
    {
        if (!File.Exists(path)) yield break;
        const int readOnly = 1;
        var result = sqlite3_open_v2(path, out var database, readOnly, IntPtr.Zero);
        try
        {
            Check(result, database);
            Check(sqlite3_prepare_v2(database, """
                SELECT id, title, chat, updated_at FROM chat
                WHERE user_id = (SELECT id FROM user LIMIT 1)
                  AND (SELECT COUNT(*) FROM user) = 1
                """, -1, out var statement, IntPtr.Zero), database);
            try
            {
                while ((result = sqlite3_step(statement)) == 100)
                    yield return new Chat(Text(statement, 0) ?? "", Text(statement, 1), Text(statement, 2) ?? "{}", sqlite3_column_int64(statement, 3));
                if (result != 101) Check(result, database);
            }
            finally { sqlite3_finalize(statement); }
        }
        finally { if (database != IntPtr.Zero) sqlite3_close(database); }
    }

    private static string? Text(IntPtr statement, int column) => Marshal.PtrToStringUTF8(sqlite3_column_text(statement, column));

    private static void Check(int status, IntPtr database)
    {
        if (status != 0)
            throw new InvalidDataException($"無法讀取舊聊天資料庫（SQLite {status}）：{Marshal.PtrToStringUTF8(sqlite3_errmsg(database))}");
    }

    [DllImport("winsqlite3.dll", CallingConvention = CallingConvention.Cdecl)]
    private static extern int sqlite3_open_v2([MarshalAs(UnmanagedType.LPUTF8Str)] string path, out IntPtr database, int flags, IntPtr vfs);
    [DllImport("winsqlite3.dll", CallingConvention = CallingConvention.Cdecl)]
    private static extern int sqlite3_prepare_v2(IntPtr database, [MarshalAs(UnmanagedType.LPUTF8Str)] string sql, int bytes, out IntPtr statement, IntPtr tail);
    [DllImport("winsqlite3.dll", CallingConvention = CallingConvention.Cdecl)]
    private static extern int sqlite3_step(IntPtr statement);
    [DllImport("winsqlite3.dll", CallingConvention = CallingConvention.Cdecl)]
    private static extern IntPtr sqlite3_column_text(IntPtr statement, int column);
    [DllImport("winsqlite3.dll", CallingConvention = CallingConvention.Cdecl)]
    private static extern long sqlite3_column_int64(IntPtr statement, int column);
    [DllImport("winsqlite3.dll", CallingConvention = CallingConvention.Cdecl)]
    private static extern IntPtr sqlite3_errmsg(IntPtr database);
    [DllImport("winsqlite3.dll", CallingConvention = CallingConvention.Cdecl)]
    private static extern int sqlite3_finalize(IntPtr statement);
    [DllImport("winsqlite3.dll", CallingConvention = CallingConvention.Cdecl)]
    private static extern int sqlite3_close(IntPtr database);
}
