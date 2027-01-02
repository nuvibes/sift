<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'ContextMenuItem',
		category: 'surface',
		role: 'one row of a menu: a verb or a checkbox, its icon, and whether it is destructive',
		basis: 'bits-ui:ContextMenu',
		states: ['default', 'filled', 'destructive', 'disabled', 'checked', 'with a shortcut']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* DRESSED BY: .ui-menu (ContextMenu styles the surface a row's own rows open onto; it is the */
	import type { Snippet } from 'svelte';
	import { ContextMenu } from 'bits-ui';
	import Hint from './Hint.svelte';
	import Scroller from './Scroller.svelte';
	import { theMenu } from './menu-portal';
	import { opensOnAPress } from './menu-touch';
	import { givesWayToARestingPointer } from './menu-resting.svelte';
	import { phoneWidth } from './phone-width.svelte';
	import SheetHead from './SheetHead.svelte';
	import { closesOnBack } from '$lib/shell/close-on-back.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import type { IconName } from '$lib/design/icons';

	interface Row {
		label: string;
		icon?: IconName;
		filled?: boolean;
		destructive?: boolean;
		disabled?: boolean;
		why?: string;
		checked?: boolean;
		oneOf?: boolean;
		fit?: boolean;
		note?: string;
	}

	type Props = Row &
		(
			| { children: Snippet; fit?: boolean; onselect?: never; href?: never; onfollow?: never }
			| { children?: never; fit?: never; onselect: () => void; href?: never; onfollow?: never }
			| {
					children?: never;
					fit?: never;
					onselect?: () => void;
					href: string;
					onfollow?: (event: MouseEvent) => void;
			  }
		);

	let {
		label,
		icon,
		filled = false,
		destructive = false,
		disabled = false,
		why,
		fit = false,
		checked,
		oneOf = false,
		note,
		children,
		onselect,
		href,
		onfollow
	}: Props = $props();

	const menu = theMenu();

	let subOpen = $state(false);

	let subTrigger = $state<HTMLElement | null>(null);
	givesWayToARestingPointer({
		open: () => subOpen,
		close: () => (subOpen = false),
		trigger: () => subTrigger
	});

	function stepBack(): void {
		subOpen = false;
	}

	closesOnBack({ open: () => subOpen, close: stepBack });
</script>

{#if why !== undefined}
	<Hint onlyWhy heading={label} sentence={why} stretch>{@render row()}</Hint>
{:else}
	{@render row()}
{/if}

{#snippet row()}
	{#if children}
		<ContextMenu.Sub bind:open={subOpen}>
			<ContextMenu.SubTrigger
				class="item"
				{disabled}
				bind:ref={subTrigger}
				onpointermove={phoneWidth.yes ? opensOnAPress : undefined}
			>
				{#if icon}<Icon name={icon} {filled} />{/if}
				<span class="said">
					<span>{label}</span>
					{#if note}<span class="note">{note}</span>{/if}
				</span>
				<span class="arrow"><Icon name="chevron_right" size={16} /></span>
			</ContextMenu.SubTrigger>

			<ContextMenu.Portal to={menu.where() ?? undefined}>
				{#if phoneWidth.yes}
					<!-- DRESSED BY: .menu-sheet, .pushed (ContextMenu styles the sheet every menu is at a phone width) -->
					<ContextMenu.SubContentStatic class="ui-menu menu-sheet pushed">
						<SheetHead title={label} live={subOpen} inMenu onclose={menu.close} onback={stepBack} />
						<Scroller arrows>
							{@render children()}
						</Scroller>
					</ContextMenu.SubContentStatic>
				{:else}
					<ContextMenu.SubContent class="ui-menu {fit ? 'fits' : ''}">
						<Scroller arrows>
							{@render children()}
						</Scroller>
					</ContextMenu.SubContent>
				{/if}
			</ContextMenu.Portal>
		</ContextMenu.Sub>
	{:else if checked !== undefined && oneOf}
		<ContextMenu.CheckboxItem {disabled} {checked} onSelect={() => onselect?.()}>
			{#snippet child({ props })}
				<div {...props} role="menuitemradio" class="item {destructive ? 'destructive' : ''}">
					<span class="tick" class:unpicked={!checked}><Icon name="check" {filled} /></span>
					<span>{label}</span>
				</div>
			{/snippet}
		</ContextMenu.CheckboxItem>
	{:else if checked !== undefined}
		<ContextMenu.CheckboxItem
			class="item {destructive ? 'destructive' : ''} {why === undefined ? '' : 'explained'}"
			{disabled}
			{checked}
			onSelect={(event: Event) => {
				event.preventDefault();
				onselect?.();
			}}
		>
			<Icon name={checked ? 'check_box' : 'check_box_outline_blank'} {filled} />
			<span>{label}</span>
		</ContextMenu.CheckboxItem>
	{:else if href !== undefined}
		<ContextMenu.Item {disabled} onSelect={onselect}>
			{#snippet child({ props })}
				<a
					{...props}
					class="item link {destructive ? 'destructive' : ''}"
					{href}
					onclick={(event: MouseEvent) => {
						(props.onclick as ((event: MouseEvent) => void) | undefined)?.(event);
						onfollow?.(event);
					}}
				>
					{#if icon}<Icon name={icon} {filled} />{/if}
					<span class="said">
						<span>{label}</span>
						{#if note}<span class="note">{note}</span>{/if}
					</span>
				</a>
			{/snippet}
		</ContextMenu.Item>
	{:else}
		<ContextMenu.Item
			class="item {destructive ? 'destructive' : ''} {why === undefined ? '' : 'explained'}"
			{disabled}
			onSelect={onselect}
		>
			{#if icon}<Icon name={icon} {filled} />{/if}
			<span class="said">
				<span>{label}</span>
				{#if note}<span class="note">{note}</span>{/if}
			</span>
		</ContextMenu.Item>
	{/if}
{/snippet}

<style>
	:global(.ui-menu .item) {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		padding: var(--menu-row-padding);
		border-radius: var(--menu-row-radius);
		font: var(--text-body);
		color: var(--sift-ink);
		cursor: pointer;
		user-select: none;
		transition: background var(--dur-instant) var(--ease);
	}

	.tick {
		display: inline-flex;
	}

	.tick.unpicked {
		visibility: hidden;
	}

	:global(.ui-menu a.item.link) {
		text-decoration: none;
	}

	:global(.ui-menu .item[data-highlighted]) {
		background: var(--menu-row-highlight);
	}

	:global(.ui-menu.fits) {
		min-inline-size: 0;
	}

	:global(.ui-menu .item.explained) {
		inline-size: 100%;
	}

	:global(.ui-menu .item[data-disabled]) {
		opacity: var(--disabled-opacity);
		cursor: default;
	}

	:global(.ui-menu .item.destructive) {
		color: var(--sift-bad-text);
	}

	:global(.ui-menu .item.destructive[data-highlighted]) {
		background: var(--sift-bad-bg);
		color: var(--sift-bad-text);
	}

	:global(.ui-menu .arrow) {
		display: inline-flex;
		margin-inline-start: auto;
		color: var(--sift-ink-3);
	}

	.said {
		display: flex;
		flex: 1 1 auto;
		min-inline-size: 0;
		flex-direction: column;
	}

	.note {
		contain: inline-size;
		font: var(--text-label);
		color: var(--sift-ink-3);
	}

	:global(.ui-menu .item[data-highlighted]) .note {
		color: var(--sift-ink);
	}
</style>
