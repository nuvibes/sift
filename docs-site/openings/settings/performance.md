Performance is where you see what your computer is, how much Sift does on it at the same time, and how Sift is keeping up. To open it, go to [Settings > Performance](/settings/performance).

Come here to benchmark your computer, to download GPU support, or to change how much Sift does at the same time.

![The Performance pane in Settings](../../../assets/screens/settings-performance.jpg)

## On this pane

The pane draws these groups, in this order:

- **Device running Sift**: its CPU, threads, memory, GPU, driver and video encoders, and what face recognition, Smart Search and converting video run on. **Copy this device's details** copies them.
- <a id="performance.graphics_card"></a>**GPU**: whether Sift can use an NVIDIA GPU. **Download the GPU runtime** downloads GPU support, and **Test the GPU** checks that a real model runs on it.
- **Benchmarking this device**: **Benchmark this device** measures what your computer can do and suggests how many things Sift does at the same time.
- <a id="performance.smb-signing"></a>**Signing on network shares**: whether Windows asks every NAS or PC it opens files from to sign what it sends. Signing proves that nobody on the network changed your files on their way. It's only in the Sift app on the PC running Sift, for an admin, when a library folder is on a network share. See [Turn signing off for a while](/settings/performance#turn-signing-off-for-a-while).
- **Is Sift keeping up?**: whether Sift has stopped responding since it started, with the readings behind the answer. **For a bug report** holds the tables to copy into a report.
- <a id="performance.gpu-remove"></a>**GPU support**: **Delete GPU support** sends face recognition, Smart Search and watermark reading back to the CPU and frees the disk space.

## Rows the pane draws by hand

- **Concurrency**: **Edit** opens how many tasks, previews and folder scans run at the same time, and how much of your computer face recognition may use.

The rows below under **Every setting** are on the pane itself and on the Concurrency page behind **Edit**.

## Turn signing off for a while

**Turn signing off** may speed up large files, and copying to a slower NAS. It does little for opening photos. It applies to your whole PC, not only to Sift, so do it only on a network you trust.

1. Click **Turn signing off** and give your password.
2. Confirm in the window that opens.
3. Approve the change when Windows asks.

Turning it back on asks only for Windows' approval. Sift then shows what Windows reports, because a PC your organization manages can put the setting back.

A connection that's already open keeps its signing until Windows connects again, so you may need to restart the PC. A NAS that demands signing keeps it either way.

While signing is off, you get a reminder each time the window opens, and once a day. **Keep it off** ends the reminders on your PC.
