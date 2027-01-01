<script lang="ts">
	import Scroller from '$lib/components/common/Scroller.svelte';
	import BackButton from '$lib/components/common/BackButton.svelte';
	import { untrack, type Snippet } from 'svelte';
	import Icon from '$lib/components/Icon.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import MarkedText from '$lib/components/common/MarkedText.svelte';
	import Pressable from '$lib/components/common/Pressable.svelte';
	import { session } from '$lib/shell/session.svelte';
	import { labelFor, resolveAddress, SETTINGS_GROUPS, type SettingsSection } from './sections';
	import SettingsSearch from './SettingsSearch.svelte';
	import {
		firstMatch,
		firstResult,
		grouped,
		indexOf,
		matchedIn,
		nameToFind,
		type Searchable
	} from './search';
	import { crumbsOf } from './settings-path';
	import { revealNamed, RING_MS } from '$lib/settings-ui/settings-anchor.svelte';
	import { fetchSettings } from '$lib/settings-ui/settings';
	import { settingChanges } from '$lib/library/changes.svelte';
	import {
		openSettings,
		SETTINGS_LIST_ON_A_PHONE,
		showSettingsSection
	} from '$lib/settings-ui/settings-view';

	interface Props {
		current: string;
		showingSection: boolean;
		onselect?: (id: string) => void;
		children: Snippet;
	}

	let { current, showingSection, onselect, children }: Props = $props();

	let found = $state<Searchable[]>([]);

	let typed = $state('');
	const searching = $derived(typed.trim().length > 0);

	let paneBox: HTMLElement | null = null;

	$effect.pre(() => {
		void current;
		if (paneBox) paneBox.scrollTop = 0;
	});

	$effect(() => {
		void settingChanges.generation;
		const admin = session.isAdmin;
		let alive = true;
		void fetchSettings()
			.then((sections) => {
				if (alive) found = indexOf(sections, admin);
			})
			.catch(() => undefined);
		return () => {
			alive = false;
		};
	});

	function open(section: string, key?: string, show?: string, name?: string) {
		const named = () => {
			if (!key && name) void revealNamed(name, resolveAddress(section, key, show).section);
		};
		if (!onselect) {
			openSettings(section, key, show);
			named();
			return;
		}
		if (!key && !show) {
			onselect(section);
			named();
			return;
		}
		showSettingsSection(section, key, show);
	}

	const groups = $derived(
		SETTINGS_GROUPS.map((group) => ({
			...group,
			sections: group.sections.filter((section) => !section.admin || session.isAdmin)
		})).filter((group) => group.sections.length > 0)
	);

	const offered = $derived(groups.flatMap((group) => group.sections));

	const results = $derived(grouped(found, offered, typed));

	const walk = $derived(
		results.flatMap((group) => [
			{
				id: `found-${group.section.id}`,
				section: group.section.id,
				key: undefined as string | undefined,
				show: undefined as string | undefined,
				name: undefined as string | undefined
			},
			...group.entries.map((entry) => ({
				id: `found-${group.section.id}-${entry.key ?? entry.name}`,
				section: entry.section,
				key: entry.key,
				show: entry.show,
				name: nameToFind(entry)
			}))
		])
	);

	let cursor = $state(-1);

	$effect(() => {
		void typed;
		cursor = -1;
	});

	const active = $derived(cursor >= 0 ? walk[cursor] : undefined);

	function onSearchKeys(event: KeyboardEvent) {
		if (!searching || walk.length === 0) return;
		if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
			event.preventDefault();
			const down = event.key === 'ArrowDown';
			cursor =
				cursor < 0
					? down
						? 0
						: walk.length - 1
					: (cursor + (down ? 1 : -1) + walk.length) % walk.length;
			document.getElementById(walk[cursor].id)?.scrollIntoView({ block: 'nearest' });
			return;
		}
		if (event.key === 'Enter') {
			const target = active ?? firstResult(results, typed);
			if (!target) return;
			event.preventDefault();
			choose(target.section, target.key, target.show, target.name);
		}
	}

	function choose(section: string, key?: string, show?: string, name?: string) {
		open(section, key, show, name);
		typed = '';
	}

	function onSearchPaste(event: ClipboardEvent) {
		const text = event.clipboardData?.getData('text/plain') ?? '';
		const crumbs = crumbsOf(text);
		if (!crumbs) return;
		const groups = grouped(found, offered, text);
		const target = firstResult(groups, text);
		if (!target) return;
		event.preventDefault();
		choose(target.section, target.key, target.show, target.name);
		landed = groups[0]?.entries[0]?.name ?? groups[0]?.section.label;
	}

	let landed = $state<string | undefined>(undefined);
	$effect(() => {
		if (landed === undefined) return;
		const gone = setTimeout(() => (landed = undefined), RING_MS);
		return () => clearTimeout(gone);
	});
	$effect(() => {
		if (searching) landed = undefined;
	});

	let previewing: string | null = null;
	$effect(() => {
		const asked = searching;
		const first = firstMatch(results);
		untrack(() => {
			if (!asked) {
				previewing = null;
				return;
			}
			if (first === null || first === previewing) return;
			previewing = first;
			if (first !== current) open(first);
		});
	});

	const labelOf = labelFor;
</script>

<div class="settings" class:showing-section={showingSection}>
	<p class="title">Settings</p>

	<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
	<div class="search-slot" onkeydown={onSearchKeys} onpaste={onSearchPaste} role="none">
		<SettingsSearch bind:typed activeId={active?.id} {landed} />
	</div>

	<div class="sections-slot">
		<Scroller>
			{#if searching}
				<nav class="results" aria-label="Search results">
					{#if results.length === 0}
						<div class="no-match">
							<Empty scope="block">No matching settings.</Empty>
						</div>
					{:else}
						<ul>
							{#each results as group (group.section.id)}
								{@const here = group.section.id === current}
								{@const id = `found-${group.section.id}`}
								<li>
									<Pressable
										{id}
										class="item {here ? 'active' : ''} {active?.id === id ? 'on' : ''}"
										feedback="wash"
										radius="sm"
										aria-current={here ? 'page' : undefined}
										onclick={() => choose(group.section.id)}
									>
										<Icon name={group.section.icon} size={18} />
										<!-- quirk: A flex box makes every run of text and every mark directly inside it an item of its own -->
										<span class="found">
											<MarkedText text={group.section.label} {typed} />
										</span>
									</Pressable>

									{#if group.entries.length > 0}
										<ul class="under">
											{#each group.entries as entry, at (`${at}:${entry.key ?? entry.name}`)}
												{@const id = `found-${group.section.id}-${entry.key ?? entry.name}`}
												<li>
													<Pressable
														{id}
														class="item {active?.id === id ? 'on' : ''}"
														feedback="wash"
														radius="sm"
														onclick={() =>
															choose(entry.section, entry.key, entry.show, nameToFind(entry))}
													>
														<span class="found">
															<MarkedText text={entry.name} {typed} />
															{#if entry.help && matchedIn(entry, typed) === 'help'}
																<span class="why">
																	<MarkedText text={entry.help} {typed} />
																</span>
															{/if}
														</span>
													</Pressable>
												</li>
											{/each}
										</ul>
									{/if}
								</li>
							{/each}
						</ul>
					{/if}
				</nav>
			{:else}
				<nav class="sections" aria-label="Settings sections">
					{#each groups as group (group.heading)}
						<div class="group">
							{#if group.heading}
								<p class="heading section-label" id="group-{group.heading}">{group.heading}</p>
							{/if}
							<ul aria-labelledby={group.heading ? `group-${group.heading}` : undefined}>
								{#each group.sections as section (section.id)}
									{@const active = section.id === current}
									<li>
										{#if onselect}
											<Pressable
												class="item {active ? 'active' : ''}"
												feedback="wash"
												radius="sm"
												aria-current={active ? 'page' : undefined}
												onclick={() => onselect(section.id)}
											>
												<Icon name={section.icon} size={18} />
												{section.label}
											</Pressable>
										{:else}
											<a
												href="/settings/{section.id}"
												class="item"
												class:active
												aria-current={active ? 'page' : undefined}
											>
												<Icon name={section.icon} size={18} />
												{section.label}
											</a>
										{/if}
									</li>
								{/each}
							</ul>
						</div>
					{/each}
				</nav>
			{/if}
		</Scroller>
	</div>

	<div class="pane-slot">
		<div class="back-slot">
			<BackButton to={SETTINGS_LIST_ON_A_PHONE.href} label={SETTINGS_LIST_ON_A_PHONE.label} />
		</div>
		<Scroller onviewport={(element) => (paneBox = element)}>
			<section class="pane" aria-label={labelOf(current)}>
				<div class="measure">
					{@render children()}
				</div>
			</section>
		</Scroller>
	</div>
</div>

<style>
	.settings {
		display: grid;
		grid-template-columns: 220px minmax(0, 1fr);
		grid-template-areas:
			'title .'
			'search pane'
			'nav pane';
		grid-template-rows: auto auto minmax(0, 1fr);
		gap: var(--space-5) var(--space-8);
		align-items: start;
		padding: var(--space-6);
		max-inline-size: none;
	}

	.search-slot {
		grid-area: search;
		min-inline-size: 0;
	}

	.title {
		grid-area: title;
		padding-inline: var(--space-3);
	}

	.sections-slot {
		grid-area: nav;
		min-block-size: 0;
		min-inline-size: 0;
	}

	.pane-slot {
		grid-area: pane;
		min-block-size: 0;
		min-inline-size: 0;
	}

	@media (min-width: 768px) and (not ((pointer: coarse) and (max-height: 500px) and (max-width: 1023px))) {
		.settings {
			block-size: 100%;
			min-block-size: 0;
			align-items: stretch;
		}

		.title {
			padding-inline-start: calc(var(--space-2) + var(--space-3));
		}

		.pane {
			padding-inline-end: 0;
		}

		.search-slot {
			padding-inline: var(--space-2) var(--space-3);
			padding-block-start: var(--space-2);
		}

		.sections,
		.results,
		.pane {
			min-block-size: 0;
			padding-block: var(--space-2);
			padding-inline-start: var(--space-2);
		}

		.pane-slot {
			margin-inline-start: calc(-1 * (var(--space-6) + var(--space-1)));
		}

		.pane {
			padding-inline-start: calc(var(--space-2) + var(--space-6) + var(--space-1));
		}

		.sections,
		.results {
			padding-inline-end: var(--space-3);
		}

		.pane > :global(*) {
			padding-inline-end: var(--space-4);
		}

		:global(main:has(.settings .pane)) {
			padding: 0;
			overflow: hidden;
		}
	}

	.title {
		margin: 0;
		font: var(--text-display);
	}

	.group + .group {
		margin-block-start: var(--space-5);
		padding-block-start: var(--space-5);
		border-block-start: 1px solid var(--sift-line);
	}

	.heading {
		margin: 0 0 var(--space-2);
		padding-inline: var(--space-3);
		cursor: default;
		user-select: none;
	}

	ul {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
		gap: var(--space-half);
	}

	nav :global(.item) {
		position: relative;
		display: flex;
		align-items: center;
		gap: var(--space-3);
		inline-size: 100%;
		padding: var(--space-2) var(--space-3);
		border: 0;
		border-radius: var(--radius-sm);
		background: none;
		color: var(--sift-ink-2);
		text-align: start;
		text-decoration: none;
		font: var(--text-body);
		cursor: pointer;
		user-select: none;
		transition: background-color var(--dur-instant) var(--ease);
	}

	nav :global(.item.on) {
		background: var(--sift-surface-2);
		color: var(--sift-ink);
	}

	@media (hover: hover) {
		nav :global(.item:hover) {
			background: var(--sift-surface-2);
			color: var(--sift-ink);
		}
	}

	nav :global(.item.active) {
		background: var(--sift-accent-bg);
		color: var(--sift-accent-text);
	}

	nav :global(.item.active::before) {
		content: '';
		position: absolute;
		inset-block: 6px;
		inset-inline-start: 0;
		inline-size: var(--marker-bar-width);
		border-radius: 0 var(--radius-sm) var(--radius-sm) 0;
		background: var(--sift-accent);
	}

	.results > ul > li + li {
		margin-block-start: var(--space-4);
	}

	.results .under {
		padding-inline-start: 0;
	}

	.results .found {
		min-inline-size: 0;
	}

	.results .why {
		display: block;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.results .no-match {
		padding: var(--space-2) var(--space-3);
	}

	.pane {
		min-inline-size: 0;
	}

	.measure {
		max-inline-size: none;
	}

	.back-slot {
		display: none;
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.back-slot {
			display: flex;
			flex: none;
			align-items: center;
			min-block-size: var(--touch-target);
		}

		.settings {
			block-size: 100%;
			min-block-size: 0;
		}

		.pane-slot {
			display: flex;
			flex-direction: column;
			align-self: stretch;
		}

		.pane-slot > :global(.scroll-root) {
			flex: 1 1 0;
			margin-inline: calc(-1 * (var(--space-4) + var(--safe-left)))
				calc(-1 * (var(--space-4) + var(--safe-right)));
		}

		.pane {
			padding-inline: calc(var(--space-4) + var(--safe-left))
				calc(var(--space-4) + var(--safe-right));
		}

		.pane {
			padding-block-end: calc(var(--space-4) + var(--safe-bottom));
		}

		.settings {
			grid-template-columns: minmax(0, 1fr);
			grid-template-areas:
				'title'
				'search'
				'nav'
				'pane';
			grid-template-rows: auto auto auto minmax(0, 1fr);
			gap: 0;
			padding: calc(var(--space-4) + var(--safe-top)) calc(var(--space-4) + var(--safe-right)) 0
				calc(var(--space-4) + var(--safe-left));
		}

		.title {
			margin-block-end: var(--space-4);
		}

		.settings.showing-section .search-slot {
			display: none;
		}

		.settings.showing-section .sections {
			display: none;
		}

		.settings.showing-section .title {
			display: none;
		}

		.settings:not(.showing-section) .pane {
			display: none;
		}
	}
</style>
