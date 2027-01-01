<script lang="ts">
	/* NOT ON THE GALLERY: it is drawn only while a session Sift restarted under has its saved keys locked, a condition that cannot be produced on demand. */

	import Button from '$lib/components/common/Button.svelte';
	import ShellBanner from '$lib/components/common/ShellBanner.svelte';
	import UnlockField from '$lib/settings-ui/UnlockField.svelte';
	import { imports } from '$lib/library/imports.svelte';
	import { unlock } from '$lib/shell/unlock.svelte';

	$effect(() => unlock.follow(imports.queue === null ? null : imports.passwordWanted));
</script>

{#if unlock.shown(imports.passwordWanted)}
	<ShellBanner testId="unlock-banner" wraps>
		Your saved keys, cookies and tunnels are locked because Sift restarted. Enter your password to
		unlock them.
		{#snippet action()}
			<span class="act">
				<UnlockField layout="inline">
					{#snippet beside()}
						<Button onclick={() => unlock.notNow(imports.passwordWanted)}>Not now</Button>
					{/snippet}
				</UnlockField>
			</span>
		{/snippet}
	</ShellBanner>
{/if}

<style>
	.act {
		display: flex;
		flex: 1 1 auto;
		justify-content: flex-end;
	}
</style>
