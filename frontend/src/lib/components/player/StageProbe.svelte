<script lang="ts">
	/* WHY NOT SHARED: button: this is a test fixture, not interface. */
	import { getStage } from './stage.svelte';

	const frame = getStage();
</script>

<button type="button" class="probe-fullscreen" onclick={() => frame?.toggleFullscreen()}>
	{frame?.isFullscreen ? 'leave' : 'enter'}
</button>

<button type="button" class="probe-keep" onclick={() => frame?.keep(true)}>keep</button>
<button type="button" class="probe-release" onclick={() => frame?.keep(false)}>release</button>
<button type="button" class="probe-plays" onclick={() => frame?.plays(true)}>plays</button>
<button type="button" class="probe-stops" onclick={() => frame?.plays(false)}>stops</button>
<button type="button" class="probe-wake" onclick={() => frame?.wake()}>wake</button>
<button type="button" class="probe-aside" onclick={() => frame?.aside()}>
	{frame?.alone ? 'alone' : 'aside'}
</button>
<span class="probe-has-frame">{frame ? 'yes' : 'no'}</span>
