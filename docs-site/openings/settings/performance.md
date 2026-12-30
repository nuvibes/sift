Use Performance to benchmark the computer running Sift, download GPU support and change how much Sift does at the same time. To open it, go to [Settings > Performance](/settings/performance).

![The Performance pane in Settings](../../../assets/screens/settings-performance.jpg)

## On this pane

The pane draws these groups, in this order:

- **Is Sift keeping up?**: whether Sift has stopped responding since it started, with the readings behind the answer. **For a bug report** holds the tables to copy into a report.
- **Background work**: the **Concurrency** row. Its **Edit** sets how many tasks, previews and folder scans run at the same time. It also sets how much of the computer face recognition may use. On **Automatic**, each number is grayed and shows what Sift uses now, which is what the benchmark measured. Choose **Manual** to set the number yourself, and the benchmark never changes it.
- **Benchmarking the computer running Sift**: **Benchmark the computer running Sift** measures what it can do. Every number on **Automatic** uses the result as soon as the benchmark finishes. Under it are the numbers you set yourself that differ from the measured ones, with **Use the measured number**, which sets them to **Automatic**. One line counts the measured numbers Sift already uses, and one counts the readings taken while other programs were busy.
- **What the benchmark measured**: what each step found, the measured numbers Sift uses and the readings that may be off, folded until you open it.
- **Your drives and shares**: one row for each drive and network share your library is on. Each row shows its top speed and how many library folders are on it. **Details** shows each step of the reading.
- <a id="performance.smb-signing"></a>**Signing on network shares**: whether Windows asks every NAS or computer it opens files from to sign what it sends. **Turn signing off** is at the end of its row. Signing proves that nobody on the network changed your files on their way. It's only in the Sift app on the computer running Sift, for an admin, when a library folder is on a network share. In any other window, you see where to set it. See [Turn signing off for a while](/settings/performance#turn-signing-off-for-a-while).
- **The PC running Sift**: its CPU, memory and GPU. Its threads, driver, video encoders and what face recognition, Smart Search and converting video run on are under **More about this**. **Copy these details** copies them.
- <a id="performance.graphics_card"></a>**GPU**: whether Sift can use an NVIDIA or AMD GPU. **Download GPU support** downloads GPU support, and **Test the GPU** checks that a real model runs on it.
- <a id="performance.gpu-remove"></a>**GPU support**: last on the pane. **Delete GPU support** sends face recognition, Smart Search and watermark reading back to the CPU and frees the disk space.

The rows below under **Every setting** are on the pane itself and on the Concurrency page behind **Edit**.

## Turn signing off for a while

**Turn signing off** may speed up large files, and copying to a slower NAS. It does little for opening photos. It applies to the whole computer running Sift, not only to Sift, so do it only on a network you trust.

1. Click **Turn signing off** and give your password.
2. Confirm in the window that opens.
3. Approve the change when Windows asks.

Turning it back on asks only for Windows' approval. Sift then shows what Windows reports, because a computer your organization manages can put the setting back.

A connection that's already open keeps its signing until Windows connects again, so restart the computer if a share stays slow. A NAS that demands signing keeps it whatever you choose.

While signing is off, you get a reminder each time the window opens, and once a day. **Keep signing off** ends the reminders on the computer running Sift.
