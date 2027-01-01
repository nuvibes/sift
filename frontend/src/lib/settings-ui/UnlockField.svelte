<script lang="ts">
	/* NOT ON THE GALLERY: it is drawn only while a session's saved keys are locked, a state the gallery cannot produce without a restart. */

	import { onMount, type Snippet } from 'svelte';
	import Button from '$lib/components/common/Button.svelte';
	import FormCard from '$lib/components/common/FormCard.svelte';
	import PasswordInput from '$lib/components/common/PasswordInput.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import FieldRow from './FieldRow.svelte';
	import { REFUSED, unlock } from '$lib/shell/unlock.svelte';
	import { GREYED } from '$lib/tips/greyed';

	interface Props {
		layout?: 'row' | 'inline';
		focus?: boolean;
		onunlocked?: () => void;
		beside?: Snippet;
	}

	let { layout = 'row', focus = false, onunlocked, beside }: Props = $props();

	const uid = $props.id();
	const boxId = `unlock-${uid}`;
	const errorId = `${boxId}-error`;

	let password = $state('');
	let busy = $state(false);
	let refused = $state<string | undefined>(undefined);
	let inline = $state<HTMLFormElement | undefined>(undefined);

	onMount(() => {
		if (focus) inline?.querySelector('input')?.focus();
	});

	async function send(event: SubmitEvent) {
		event.preventDefault();
		if (!password) return;
		busy = true;
		refused = undefined;
		const unlocked = await unlock.unlock(password);
		busy = false;
		if (!unlocked) {
			refused = REFUSED;
			return;
		}
		password = '';
		onunlocked?.();
	}
</script>

{#if layout === 'row'}
	<FormCard onsubmit={send}>
		<FieldRow label="Your password" error={refused}>
			{#snippet control({
				id,
				describedBy,
				invalid
			}: {
				id: string;
				describedBy: string | undefined;
				invalid: boolean;
			})}
				<PasswordInput
					{id}
					{invalid}
					bind:value={password}
					{describedBy}
					autocomplete="current-password"
				/>
			{/snippet}
			{#snippet press()}
				<Hint onlyWhy heading="Unlock" sentence={password ? '' : GREYED.noPassword}>
					<Button type="submit" disabled={busy || !password}>Unlock</Button>
				</Hint>
			{/snippet}
		</FieldRow>
	</FormCard>
{:else}
	<form class="inline" bind:this={inline} onsubmit={send}>
		<label class="name" for={boxId}>Your password</label>
		<span class="box">
			<PasswordInput
				id={boxId}
				invalid={refused !== undefined}
				bind:value={password}
				describedBy={refused ? errorId : undefined}
				autocomplete="current-password"
			/>
		</span>
		<span class="presses">
			<Hint onlyWhy heading="Unlock" sentence={password ? '' : GREYED.noPassword}>
				<Button tone="primary" type="submit" disabled={busy || !password}>Unlock</Button>
			</Hint>
			{#if beside}{@render beside()}{/if}
		</span>
		{#if refused}<p class="error" id={errorId} role="alert">{refused}</p>{/if}
	</form>
{/if}

<style>
	.inline {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-2);
		margin: 0;
	}

	.name {
		color: var(--sift-ink-2);
		font: var(--text-body-sm);
	}

	.box {
		flex: 0 1 auto;
		min-inline-size: 0;
	}

	.presses {
		margin-inline-start: auto;
		display: flex;
		align-items: center;
		justify-content: var(--row-pack, flex-end);
		gap: var(--space-2);
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.inline {
			flex: 1 1 auto;
			flex-direction: column;
			align-items: stretch;
		}

		.box :global(input) {
			inline-size: 100%;
		}
	}

	.error {
		flex-basis: 100%;
		margin: 0;
		color: var(--sift-bad-text);
		font: var(--text-body-sm);
	}
</style>
