using Npgsql;
using OpenTelemetry.Metrics;
using OpenTelemetry.Trace;
using StackExchange.Redis;

var builder = WebApplication.CreateBuilder(args);
var password = File.ReadAllText("/run/secrets/course-db-password").Trim();
var db = new NpgsqlConnectionStringBuilder
{
    Host = "course-postgres", Database = "course", Username = "course",
    Password = password, Timeout = 3, CommandTimeout = 3
};
builder.Services.AddSingleton(NpgsqlDataSource.Create(db.ConnectionString));
builder.Services.AddSingleton<IConnectionMultiplexer>(_ => ConnectionMultiplexer.Connect("course-redis:6379,abortConnect=false"));
builder.Services.AddOpenTelemetry()
    .WithTracing(t => t.AddAspNetCoreInstrumentation().AddOtlpExporter())
    .WithMetrics(m => m.AddAspNetCoreInstrumentation().AddOtlpExporter());

var app = builder.Build();
app.MapGet("/", () => "Rootless Podman course");
app.MapGet("/health", async (NpgsqlDataSource source, IConnectionMultiplexer redis) =>
{
    try
    {
        await using var command = source.CreateCommand("SELECT 1");
        await command.ExecuteScalarAsync();
        await redis.GetDatabase().PingAsync();
        return Results.Ok(new { status = "ready" });
    }
    catch (Exception)
    {
        return Results.StatusCode(503);
    }
});
app.Run();

