<script lang="ts" module>
	import type { Snippet } from 'svelte';
	import type { IconName } from '$lib/design/icons';

	export interface Answer {
		label: string;
		run: () => void;
		icon?: IconName;
		filled?: boolean;
		destructive?: boolean;
		disabled?: boolean;
		why?: string;
	}

	export interface Door {
		label: string;
		icon?: IconName;
		disabled?: boolean;
		why?: string;
		menu: Snippet;
		menuLabel: string;
		scrolls?: boolean;
	}

	export const ANSWERING = 'Answering\u2026';
</script>

<script lang="ts">
	import Button from '$lib/components/common/Button.svelte';
	import ContextMenuGroup from '$lib/components/common/ContextMenuGroup.svelte';
	import ContextMenuItem from '$lib/components/common/ContextMenuItem.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import MenuButton from '$lib/components/common/MenuButton.svelte';
	import SplitButton from '$lib/components/common/SplitButton.svelte';

	interface Props {
		yes: Answer | Door;
		rest?: readonly Answer[];
		about: string;
		busy?: boolean;
		disabled?: boolean;
		tone?: 'primary' | 'secondary';
	}

	let { yes, rest = [], about, busy = false, disabled = false, tone = 'primary' }: Props = $props();

	const door = $derived('menu' in yes ? yes : null);
	const act = $derived('menu' in yes ? null : yes);
	const whyGreyed = $derived(yes.disabled ? (yes.why ?? '') : '');
</script>

{#snippet others()}
	{@const destroys = rest.filter((one) => one.destructive)}
	{@const goes = rest.filter((one) => !one.destructive && one.icon === 'arrow_forward')}
	{@const here = rest.filter((one) => !one.destructive && one.icon !== 'arrow_forward')}
	{#each [here, goes, destroys] as part, at (at)}
		{#if part.length > 0}
			<ContextMenuGroup>
				{#each part as one (one.label)}
					<ContextMenuItem
						label={one.label}
						icon={one.icon}
						filled={one.filled}
						destructive={one.destructive}
						disabled={disabled || one.disabled}
						why={one.disabled ? one.why : undefined}
						onselect={one.run}
					/>
				{/each}
			</ContextMenuGroup>
		{/if}
	{/each}
{/snippet}

<div class="answers">
	{#if door && rest.length === 0}
		<Hint onlyWhy heading={door.label} sentence={whyGreyed}>
			<MenuButton
				label={door.menuLabel}
				disabled={disabled || busy || door.disabled}
				scrolls={door.scrolls ?? true}
			>
				{#snippet trigger({ props })}
					<Button {...props} {tone} icon={door.icon} type="button">
						{busy ? ANSWERING : door.label}
					</Button>
				{/snippet}
				{@render door.menu()}
			</MenuButton>
		</Hint>
	{:else if door}
		<SplitButton
			{tone}
			icon={door.icon}
			disabled={disabled || busy || door.disabled}
			why={{ heading: door.label, sentence: whyGreyed }}
			trailingLabel={`More for ${about}`}
			leadMenu={door.menu}
			leadMenuLabel={door.menuLabel}
			leadMenuScrolls={door.scrolls ?? true}
			menu={others}
		>
			{busy ? ANSWERING : door.label}
		</SplitButton>
	{:else if act && rest.length === 0}
		<Hint onlyWhy heading={act.label} sentence={whyGreyed}>
			<Button {tone} icon={act.icon} {busy} disabled={disabled || act.disabled} onclick={act.run}>
				{act.label}
			</Button>
		</Hint>
	{:else if act}
		<SplitButton
			{tone}
			icon={act.icon}
			disabled={disabled || busy || act.disabled}
			why={{ heading: act.label, sentence: whyGreyed }}
			trailingLabel={`More for ${about}`}
			onclick={act.run}
			menu={others}
		>
			{busy ? ANSWERING : act.label}
		</SplitButton>
	{/if}
</div>

<style>
	.answers {
		display: flex;
		justify-content: var(--card-actions-justify, flex-end);
		align-items: center;
		margin-block-start: auto;
		margin-inline-start: var(--card-actions-push, auto);
		min-inline-size: 0;
	}
</style>
