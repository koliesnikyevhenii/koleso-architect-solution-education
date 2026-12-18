---
title: Computer Science Internals for Experienced Engineers
tags: [education, computer-science, algorithms, dotnet]
status: backlog
---

# Computer Science Internals for Experienced Engineers

## Цель

Углубить фундаментальные знания Computer Science для опытного .NET-разработчика. Понимать внутреннее устройство инструментов, а не только их API. Дополнение к курсу Modern .NET Internals.

## 1. Information Theory & Data Compression

- [ ] Энтропия Шеннона, количество информации, пределы сжатия.
- [ ] Huffman Coding — префиксные коды переменной длины.
- [ ] Arithmetic Coding — арифметическое кодирование.
- [ ] LZ77 — поиск повторяющихся последовательностей в скользящем окне.
- [ ] LZ78 и LZW — словарные алгоритмы.
- [ ] DEFLATE — комбинация LZ77 и Huffman, основа GZIP, PNG и распространённого метода ZIP.
- [ ] LZ4 — быстрое словарное сжатие.
- [ ] ANS (Asymmetric Numeral Systems) и FSE (Finite State Entropy).
- [ ] Zstandard — LZ77, FSE для последовательностей, Huffman для литералов.
- [ ] Dictionary Compression — обученные словари для небольших однотипных сообщений.
- [ ] Brotli — словарное и энтропийное сжатие.
- [ ] Lossless vs Lossy Compression.

### Практика на C#

- [ ] Реализовать Huffman Encoder/Decoder.
- [ ] Реализовать упрощённый LZ77 Compressor/Decompressor.
- [ ] Проверить round-trip тестами xUnit.
- [ ] Сравнить GZIP, Brotli, LZ4 и Zstandard через BenchmarkDotNet.
- [ ] Измерить compression ratio, throughput, allocations и скорость распаковки на JSON, логах, HTML и бинарных данных.
- [ ] Проверить эффект обученного словаря на маленьких JSON-сообщениях.

### Пример Huffman Coding

| Символ | Частота | Код |
|---|---:|---|
| A | 70% | 0 |
| B | 15% | 10 |
| C | 10% | 110 |
| D | 5% | 111 |

Фиксированный код: 2 бита на символ. Huffman: 1,45 бита в среднем, экономия 27,5% без учёта метаданных.

### История

- 1948 — теория информации Клода Шеннона.
- 1952 — Huffman Coding.
- 1977 — LZ77.
- 1984 — LZW.
- 1990-е — DEFLATE.
- 2009 — публикация работы об ANS Ярека Дуды.
- 2011 — LZ4.
- 2016 — Zstandard 1.0.

## 2. Advanced Algorithms & Data Structures

- [ ] Big O, амортизированная сложность.
- [ ] Bloom Filter, Trie, B-Tree, B+Tree.
- [ ] Skip List, HyperLogLog, Hash Tables.
- [ ] Графы, вероятностные структуры данных.
- Практика: реализовать Bloom Filter и Trie на C#.

## 3. Computer Architecture

- [ ] CPU, регистры, машинные инструкции.
- [ ] CPU Cache L1/L2/L3, cache locality, cache lines, false sharing.
- [ ] SIMD, branch prediction, memory alignment.
- Практика: сравнить последовательный и случайный доступ к массивам, SIMD и скалярные операции.

## 4. Operating Systems

- [ ] Processes, Threads, Scheduling, Context Switching.
- [ ] Virtual Memory, paging, page faults.
- [ ] Syscalls, I/O, synchronization, filesystem.
- Практика: исследовать системные вызовы .NET-приложения и потребление памяти.

## 5. Database Internals

- [ ] B-Tree, LSM-Tree, WAL, MVCC.
- [ ] Buffer Pool, transactions, isolation levels.
- [ ] Query Optimizer, execution plans, indexes.
- Практика: написать простое append-only key-value хранилище и исследовать планы SQL-запросов.
- Прикладной слой для архитектора (isolation levels, репликация, шардинг, индексы и планы, CDC, multi-tenancy, PII, OLAP, pgvector) → [[Архитектура данных — курс/00 — Оглавление|Архитектура данных — курс]].

## 6. Distributed Systems

- [ ] CAP, consistency models, replication, partitioning.
- [ ] Raft, Paxos, Gossip Protocol.
- [ ] Consistent Hashing, idempotency, distributed locks.
- Практика: симуляция распределённого кластера с отказами узлов.

## 7. Networking Internals

- [ ] TCP, UDP, DNS, sockets.
- [ ] TLS, HTTP/1.1, HTTP/2, HTTP/3, QUIC.
- [ ] Congestion Control, multiplexing, flow control.
- Практика: TCP-сервер на C#, анализ трафика через Wireshark.

## 8. Compiler & Runtime Internals

- [ ] Lexer, Parser, AST, IR, SSA.
- [ ] JIT, AOT, PGO, inlining.
- [ ] CLR, GC, ThreadPool, async/await.
- Практика: написать парсер арифметических выражений и исследовать IL и JIT assembly.

## Дополнительные фундаментальные дисциплины

- Discrete Mathematics — логика, комбинаторика, графы.
- Probability Theory — вероятность и статистика.
- Cryptography — хеширование, шифрование, цифровые подписи.
- Digital Signal Processing — обработка и сжатие сигналов, изображений, аудио и видео.
- Numerical Methods — вычислительные алгоритмы и погрешности.

## Книги

- Khalid Sayood — Introduction to Data Compression.
- Steven Skiena — The Algorithm Design Manual.
- Randal Bryant, David O’Hallaron — Computer Systems: A Programmer’s Perspective.
- Alex Petrov — Database Internals.
- David MacKay — Information Theory, Inference, and Learning Algorithms ([бесплатная книга](https://www.inference.org.uk/mackay/itila/)).
- Martin Kleppmann — Designing Data-Intensive Applications.

## Бесплатные курсы и документация

- [MIT 6.006 — Introduction to Algorithms](https://ocw.mit.edu/courses/6-006-introduction-to-algorithms-spring-2020/)
- [MIT 6.046J — Design and Analysis of Algorithms](https://ocw.mit.edu/courses/6-046j-design-and-analysis-of-algorithms-spring-2015/)
- [Stanford EE376A — Information Theory](https://web.stanford.edu/class/ee376a/)
- [Princeton — Computer Architecture](https://www.coursera.org/learn/comparch)
- [Operating Systems: Three Easy Pieces](https://pages.cs.wisc.edu/~remzi/OSTEP/)
- [CMU — Database Systems](https://15445.courses.cs.cmu.edu/)
- [Nand2Tetris](https://www.nand2tetris.org/)
- [Zstandard — исходный код](https://github.com/facebook/zstd)
- [RFC 8878 — Zstandard Compression](https://www.rfc-editor.org/rfc/rfc8878.html)
- [RFC 1951 — DEFLATE](https://www.rfc-editor.org/rfc/rfc1951.html)
- [LZ4 — исходный код](https://github.com/lz4/lz4)
- [BenchmarkDotNet](https://benchmarkdotnet.org/)

> Ссылки собраны как отправные точки; их текущая доступность не проверялась.

## План обучения

Ориентир — восемь месяцев, по одному основному направлению в месяц, 30–60 минут в день. Темп свободный, без обязательных дедлайнов.

Для каждой темы: понять принцип → изучить внутреннее устройство → реализовать упрощённый вариант → измерить производительность → объяснить своими словами → найти применение в реальных проектах.

## Когда вернусь к обучению

- [ ] Начать с теории информации и Huffman Coding.
- [ ] Создать отдельный репозиторий C# для экспериментов.
- [ ] Разбить выбранный модуль на отдельные заметки Obsidian.
- [ ] Записывать результаты бенчмарков и собственные выводы.

Главная цель — не написать собственные production-библиотеки, а понять инженерные компромиссы и фундаментальные механизмы современных технологий.
