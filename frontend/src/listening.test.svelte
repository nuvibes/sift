<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<script lang="ts">
	let { heard }: { heard: () => void } = $props();
</script>

<svelte:window onresize={heard} />
<p>listening</p>
