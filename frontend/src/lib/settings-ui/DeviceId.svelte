<script lang="ts">
	/* NOT ON THE GALLERY: it is drawn on Settings > Swaps, and its one press resets this install's real device id. */
	import { faultOr } from '$lib/api/fault';
	import { onMount } from 'svelte';
	import { ApiError } from '$lib/api/client';
	import Button from '$lib/components/common/Button.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import ContextMenuItem from '$lib/components/common/ContextMenuItem.svelte';
	import LabelledRow from '$lib/components/common/LabelledRow.svelte';
	import MenuButton from '$lib/components/common/MenuButton.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import { copyText } from '$lib/shell/clipboard';
	import { settingChanges, whenChanged } from '$lib/library/changes.svelte';
	import SettingGroup from './SettingGroup.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { inFours, resetDevice, swapDevice, type SwapDevice } from '$lib/components/swap/swap';
	import { COPY as PANE } from './Swaps.search';
	import { GREYED } from '$lib/tips/greyed';

	const COPY = PANE.deviceId;

	let device = $state<SwapDevice | null>(null);
	let problem = $state<string | null>(null);
	let confirming = $state(false);
	let busy = $state(false);

	async function load(): Promise<void> {
		try {
			device = await swapDevice();
			problem = null;
		} catch (error) {
			problem = faultOr(error, COPY.cannotLoad);
		}
	}

	onMount(() => void load());
	whenChanged(settingChanges, () => void load());

	const shown = $derived(device?.device_id ? inFours(device.device_id) : null);

	async function copy(): Promise<void> {
		if (!shown) return;
		if (await copyText(shown)) toasts.show(COPY.copied);
		else toasts.show("Sift couldn't copy the device ID", { tone: 'error' });
	}

	async function reset(): Promise<void> {
		busy = true;
		try {
			device = await resetDevice();
			problem = null;
			toasts.show(COPY.wasReset);
		} catch (error) {
			problem = error instanceof ApiError ? (error.detail ?? error.message) : COPY.cannotReset;
		} finally {
			busy = false;
		}
	}
</script>

<SettingGroup id="swaps.device" heading={COPY.heading} help={COPY.help}>
	<LabelledRow
		id="swaps.device_id"
		label={COPY.label}
		help={shown || !device ? undefined : device.locked ? COPY.locked : COPY.notYet}
		foot={shown ? idLine : undefined}
	>
		{#if shown}
			<Button icon="content_copy" onclick={() => void copy()}>{COPY.copy}</Button>
		{/if}
		<Hint
			heading={COPY.more}
			sentence={shown || !device ? '' : device.locked ? GREYED.secretsLocked : COPY.notYet}
		>
			<MenuButton label={COPY.more} disabled={!shown || busy}>
				{#snippet trigger({ props })}
					<Button {...props} tone="ghost" icon="more_vert" aria-label={COPY.more} />
				{/snippet}
				<ContextMenuItem label={COPY.reset.press} onselect={() => (confirming = true)} />
			</MenuButton>
		</Hint>
	</LabelledRow>

	<Problem message={problem} />
</SettingGroup>

{#snippet idLine()}
	<span class="id">{shown}</span>
{/snippet}

<ConfirmDialog
	bind:open={confirming}
	title={COPY.reset.title}
	consequence={COPY.reset.consequence}
	confirmLabel={COPY.reset.press}
	onconfirm={() => void reset()}
/>

<style>
	.id {
		font: var(--text-data);
		font-variant-numeric: tabular-nums;
		color: var(--sift-ink);
		user-select: all;
	}
</style>
