![[Pasted image 20260330222800.png|1025]]

# Which design pattern? — decision tree (transcription)

*Text transcribed from the flowchart above: the 23 GoF patterns, chosen by answering "What problem are you solving?"*

## 1. Need to create objects? → Creational

- **How many instances?**
  - One only → **Singleton**
  - Multiple → **Complex construction?**
    - Yes, many params → **Builder**
    - No → **Who decides concrete class?**
      - Subclass → **Factory Method**
      - Need family → **Abstract Factory**
      - Clone existing → **Prototype**

## 2. Need to structure objects/classes? → Structural

**What's the goal?**

| Goal | Pattern |
|---|---|
| Match incompatible interfaces | **Adapter** |
| Simplify complex subsystem | **Facade** |
| Add responsibilities dynamically | **Decorator** |
| Control access to object | **Proxy** |
| Tree/hierarchical structure | **Composite** |
| Minimize memory with sharing | **Flyweight** |
| Separate abstraction from implementation | **Bridge** |

## 3. Need to handle behavior/algorithms? → Behavioral

**What behavior?**

| Behavior | Pattern |
|---|---|
| Pass request through chain | **Chain of Responsibility** |
| Encapsulate request/undo | **Command** |
| Traverse collection | **Iterator** |
| Centralize communication | **Mediator** |
| Save/restore state | **Memento** |
| Notify multiple objects | **Observer** |
| Behavior changes with state | **State** |
| Switch algorithms at runtime | **Strategy** |
| Define algorithm skeleton | **Template Method** |
| Operations on object structure | **Visitor** |

Related: [[Api architecture Patterns]]
