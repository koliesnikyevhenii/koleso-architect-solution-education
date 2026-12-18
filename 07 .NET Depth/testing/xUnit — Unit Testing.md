# xUnit — Unit Testing in .NET

## What is xUnit

xUnit is the de facto standard testing framework for .NET. It ships as a NuGet package and is used by ASP.NET Core, EF Core, and most major .NET OSS projects.

> [!info] Versions
> - **xUnit v2** — current widely used version (2.9.x)
> - **xUnit v3** — released 2025, better async/cancellation support

---

## Setup

```xml
<!-- .csproj -->
<PackageReference Include="Microsoft.NET.Test.Sdk" Version="17.*" />
<PackageReference Include="xunit" Version="2.9.*" />
<PackageReference Include="xunit.runner.visualstudio" Version="3.*" />
<PackageReference Include="coverlet.collector" Version="6.*" />

<!-- Optional but recommended -->
<PackageReference Include="FluentAssertions" Version="7.*" />
<PackageReference Include="NSubstitute" Version="5.*" />
```

```bash
# Run all tests
dotnet test

# Run with output
dotnet test --verbosity normal

# Run specific test class
dotnet test --filter "FullyQualifiedName~MyServiceTests"

# Run specific test method
dotnet test --filter "DisplayName~should_return_null_when_not_found"
```

---

## Core Concepts

### \[Fact\] — Simple test

A test with no parameters. The most common type.

```csharp
public class CalculatorTests
{
    [Fact]
    public void Add_TwoPositiveNumbers_ReturnsSum()
    {
        var calculator = new Calculator();

        var result = calculator.Add(2, 3);

        Assert.Equal(5, result);
    }
}
```

### \[Theory\] — Data-driven test

Same test logic, multiple input sets. Replaces copy-pasting the same test with different values.

```csharp
[Theory]
[InlineData(2, 3, 5)]
[InlineData(0, 0, 0)]
[InlineData(-1, 1, 0)]
[InlineData(100, -50, 50)]
public void Add_VariousInputs_ReturnsCorrectSum(int a, int b, int expected)
{
    var result = new Calculator().Add(a, b);

    Assert.Equal(expected, result);
}
```

### \[MemberData\] — Complex data sets

When `[InlineData]` isn't enough (objects, nulls, large sets).

```csharp
public class OrderTests
{
    public static IEnumerable<object[]> InvalidOrders =>
    [
        [new Order { Total = -1 }, "Total must be positive"],
        [new Order { Total = 0  }, "Total must be positive"],
        [new Order { Items = [] }, "Order must have items"],
    ];

    [Theory]
    [MemberData(nameof(InvalidOrders))]
    public void Validate_InvalidOrder_ReturnsError(Order order, string expectedMessage)
    {
        var result = new OrderValidator().Validate(order);

        Assert.Contains(expectedMessage, result.Errors);
    }
}
```

---

## Test Lifecycle

> [!important]
> xUnit creates a **new class instance per test**. There is no `[SetUp]` / `[TearDown]` like NUnit. Use the constructor and `IDisposable` instead.

```csharp
public class UserServiceTests : IDisposable
{
    private readonly UserService _sut;
    private readonly FakeRepository _repo;

    // Runs before each test (constructor = SetUp)
    public UserServiceTests()
    {
        _repo = new FakeRepository();
        _sut = new UserService(_repo);
    }

    [Fact]
    public void GetUser_ExistingId_ReturnsUser() { ... }

    // Runs after each test (IDisposable = TearDown)
    public void Dispose()
    {
        _repo.Dispose();
    }
}
```

### Shared setup across tests — \[IClassFixture\]

When setup is expensive (e.g. starting a DB, HTTP server) and you want it once per class:

```csharp
public class DatabaseFixture : IDisposable
{
    public TestDatabase Db { get; } = new TestDatabase();
    public void Dispose() => Db.Dispose();
}

public class UserRepositoryTests : IClassFixture<DatabaseFixture>
{
    private readonly DatabaseFixture _fixture;

    public UserRepositoryTests(DatabaseFixture fixture)
    {
        _fixture = fixture;
    }

    [Fact]
    public void Save_ValidUser_PersistsToDb()
    {
        // _fixture.Db is shared across all tests in this class
    }
}
```

---

## Assertions

### Built-in xUnit Assert

```csharp
// Equality
Assert.Equal(expected, actual);
Assert.NotEqual(expected, actual);

// Null
Assert.Null(value);
Assert.NotNull(value);

// Boolean
Assert.True(condition);
Assert.False(condition);

// Collections
Assert.Empty(collection);
Assert.Single(collection);
Assert.Contains(item, collection);
Assert.DoesNotContain(item, collection);

// Exceptions
Assert.Throws<ArgumentNullException>(() => sut.Method(null));

var ex = Assert.Throws<ValidationException>(() => sut.Validate(bad));
Assert.Equal("Name is required", ex.Message);

// Type
Assert.IsType<UserDto>(result);
Assert.IsAssignableFrom<IEnumerable<User>>(result);
```

### FluentAssertions (recommended)

Reads like English, gives far better failure messages.

```csharp
using FluentAssertions;

// Equality
result.Name.Should().Be("Alice");
result.Age.Should().BeGreaterThan(18);
result.Email.Should().Contain("@");

// Null
result.Should().NotBeNull();
result.Artist.Should().BeNull();

// Collections
result.Items.Should().HaveCount(3);
result.Items.Should().Contain(x => x.Id == "A1");
result.Items.Should().NotContain(x => x.IsDeleted);
result.Items.Should().BeInAscendingOrder(x => x.Name);

// Multiple assertions in one (all failures shown together)
result.Should().BeEquivalentTo(new {
    Name = "Alice",
    Age = 30,
    IsActive = true
});

// Exceptions
Action act = () => sut.Method(null);
act.Should().Throw<ArgumentNullException>()
   .WithMessage("*cannot be null*");

// Async exceptions
Func<Task> act = () => sut.MethodAsync(null);
await act.Should().ThrowAsync<ArgumentNullException>();
```

---

## Async Tests

xUnit supports `async Task` tests natively — just add `async Task` instead of `void`.

```csharp
[Fact]
public async Task GetUserAsync_ExistingId_ReturnsUser()
{
    var result = await _sut.GetUserAsync("user-1");

    result.Should().NotBeNull();
    result!.Name.Should().Be("Alice");
}

[Theory]
[InlineData("user-1", true)]
[InlineData("user-999", false)]
public async Task ExistsAsync_ReturnsCorrectResult(string id, bool expected)
{
    var result = await _sut.ExistsAsync(id);

    result.Should().Be(expected);
}
```

> [!warning]
> Never use `async void` in tests — exceptions won't be caught and the test will silently pass.

---

## Naming Convention

```
MethodName_Scenario_ExpectedResult
```

```csharp
GetUser_ExistingId_ReturnsUser()
GetUser_NonExistingId_ReturnsNull()
Validate_NullName_ThrowsArgumentNullException()
Save_DuplicateEmail_ReturnsDuplicateError()
```

---

## Test Organization

```
MyProject.Tests/
  Unit/
    Services/
      UserServiceTests.cs
      OrderServiceTests.cs
    Validators/
      OrderValidatorTests.cs
  Integration/
    Repositories/
      UserRepositoryTests.cs
  Infrastructure/
    TestDbContextFactory.cs   ← shared fixture helpers
    TestDataFactory.cs        ← builder methods for test data
```

---

## Skipping Tests

```csharp
[Fact(Skip = "JIRA-123: endpoint not implemented yet")]
public void GetOrders_ReturnsPagedResult() { ... }
```

---

## Parallelism

xUnit runs test classes in parallel by default. Tests within a class run sequentially.

```csharp
// Disable parallelism for the whole assembly (add to any file)
[assembly: CollectionBehavior(DisableTestParallelization = true)]

// Group classes to run sequentially with each other
[Collection("Database")]
public class UserRepositoryTests { ... }

[Collection("Database")]
public class OrderRepositoryTests { ... }
```

---

## Full Example

```csharp
public class UserServiceTests : IDisposable
{
    private readonly UserService _sut;
    private readonly IUserRepository _repo;

    public UserServiceTests()
    {
        _repo = Substitute.For<IUserRepository>();
        _sut = new UserService(_repo);
    }

    [Fact]
    public async Task GetByIdAsync_ExistingUser_ReturnsDto()
    {
        _repo.FindByIdAsync("u1").Returns(new User { Id = "u1", Name = "Alice" });

        var result = await _sut.GetByIdAsync("u1");

        result.Should().NotBeNull();
        result!.Name.Should().Be("Alice");
    }

    [Fact]
    public async Task GetByIdAsync_UnknownId_ReturnsNull()
    {
        _repo.FindByIdAsync(Arg.Any<string>()).Returns((User?)null);

        var result = await _sut.GetByIdAsync("unknown");

        result.Should().BeNull();
    }

    [Theory]
    [InlineData(null)]
    [InlineData("")]
    [InlineData("  ")]
    public async Task GetByIdAsync_InvalidId_ThrowsArgumentException(string? id)
    {
        Func<Task> act = () => _sut.GetByIdAsync(id!);

        await act.Should().ThrowAsync<ArgumentException>()
            .WithMessage("*id*");
    }

    public void Dispose() { }
}
```

---

## Related

- FluentAssertions
- NSubstitute — Mocking
- Integration Testing with EF Core SQLite
- Playwright E2E Testing

