Benchmark the computer running Sift, set up its GPU, and choose how many tasks run at the same time. To open these settings, go to [Settings > Performance](/settings/performance).

![The Performance pane in Settings](../../../assets/screens/settings-performance.jpg)

## On this page

- **Is Sift keeping up?**: see whether Sift has frozen or slowed down since it started. **For a bug report** has details you can copy into a bug report.
- **Background work**: click **Edit** beside **Concurrency** to set how many tasks, previews and folder scans run at the same time. You can also set how much of the computer facial recognition can use. **Automatic** uses the benchmark's results. Choose **Manual** to set a number yourself, and the benchmark won't change it.
- **Benchmarking the computer running Sift**: click **Benchmark the computer running Sift** to find the fastest settings. Sift applies the results to every setting on **Automatic**. If you set a number yourself, you can compare it with the benchmark's result here. Click **Use the measured number** to change it back to **Automatic**.
- **What the benchmark measured**: see the detailed results, and any that may be inaccurate because other apps were using the computer.
- **Your drives and shares**: see the speed of every drive and network share in your library, and how many library folders are on each. Click **Details** to see the full results.
- <a id="performance.smb-signing"></a>**Signing on network shares**: signing stops other people on your network from changing files while Windows transfers them, but it can slow down large files. Click **Turn signing off** to stop requiring it. You can only see this as an admin in the Sift app on the computer running Sift. It also needs a library folder on a network share. See [Turn signing off for a while](/settings/performance#turn-signing-off-for-a-while).
- **The computer running Sift**: see its CPU, memory and GPU. **More about this** shows more details, such as its driver and what facial recognition, Smart Search and video conversion use. Click **Copy these details** to copy them.
- <a id="performance.graphics_card"></a>**GPU**: see whether Sift can use your NVIDIA or AMD GPU. Click **Download GPU support** to set it up, and **Test the GPU** to make sure it works.
- <a id="performance.gpu-remove"></a>**GPU support**: click **Delete GPU support** to free up disk space. Facial recognition, Smart Search and watermark recognition use the CPU instead.

You can find the settings under **Every setting** on this page, or by clicking **Edit** beside Concurrency.

## Turn signing off for a while

**Turn signing off** can make large files transfer faster, especially to a slow NAS. It doesn't make much difference for photos. This changes Windows for the whole computer, not only Sift, so only do it on a network you trust.

1. Click **Turn signing off** and enter your password.
2. Confirm the change.
3. Click **Yes** when Windows asks for permission.

You can turn signing back on at any time, and you only need to give Windows permission. If your organization manages the computer, it may change this setting back.

If a network share is still slow, restart the computer so Windows reconnects to it. Some NAS devices always require signing, and this setting doesn't change that.

While signing is off, Sift reminds you once a day and each time you open the window. Click **Keep signing off** to stop the reminders on the computer running Sift.
