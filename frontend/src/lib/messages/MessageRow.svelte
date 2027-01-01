<script lang="ts">
	import Icon from '$lib/components/Icon.svelte';
	import Button from '$lib/components/common/Button.svelte';
	import Fold from '$lib/components/common/Fold.svelte';
	import ShowMore from '$lib/components/common/ShowMore.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import { hrefOfPiece } from '$lib/components/common/history';
	import { FirstFew } from '$lib/components/common/show-more.svelte';
	import { exactly, sayAgo } from '$lib/shell/when';
	import { requestHref } from '$lib/swap/swaps-page';
	import { requestOf, type Message } from './inbox.svelte';
	import { MESSAGES, iconOfKind } from './messages-words';

	interface Props {
		message: Message;
		now: number;
		onpress: (message: Message) => void;
		onshow: (message: Message) => void;
		onremove: (message: Message) => void;
		onanswer: (message: Message, action: string) => void;
	}

	let { message, now, onpress, onshow, onremove, onanswer }: Props = $props();

	const request = $derived(requestOf(message));
	const href = $derived(
		request
			? requestHref(request)
			: (message.pieces
					.map((piece) => hrefOfPiece(piece))
					.find((one): one is string => one !== null) ?? null)
	);
	const pieces = $derived(
		message.pieces.length > 0 ? message.pieces : [{ text: message.what, kind: null, href: null }]
	);

	const steps = new FirstFew(() => message.things.length);

	const isNamed = (piece: { kind: string | null; href: string | null }) =>
		piece.kind !== null || piece.href !== null;
</script>

{#snippet body()}
	<span class="glyph" aria-hidden="true"><Icon name={iconOfKind(message.kind)} size={20} /></span>
	<span class="words">
		<span class="sentence">
			{#each pieces as piece, n (n)}<span class:named={isNamed(piece)}>{piece.text}</span>{/each}
		</span>
		<Tooltip label={exactly(message.at)} placement="bottom">
			<time class="when" datetime={new Date(message.at * 1000).toISOString()}>
				{sayAgo(message.at, now)}
			</time>
		</Tooltip>
	</span>
	{#if !message.read}
		<span class="dot" aria-hidden="true"></span>
		<span class="unseen">{MESSAGES.unread}</span>
	{/if}
{/snippet}

<li class="message" class:unread={!message.read} data-kind={message.kind}>
	{#if href}
		<a class="open" {href} onclick={() => onpress(message)}>{@render body()}</a>
	{:else}
		<div class="open">{@render body()}</div>
	{/if}
	{#if message.things.length > 0}
		<div class="each">
			<Fold
				summary={MESSAGES.showEach}
				ontoggle={(open) => {
					if (open) onshow(message);
				}}
			>
				{#if message.listed}<p class="listed">{message.listed}</p>{/if}
				<ul aria-label={message.what}>
					{#each steps.of(message.things) as thing, at (at)}
						<li>
							<a href={hrefOfPiece(thing)} onclick={() => onpress(message)}>{thing.text}</a>
						</li>
					{/each}
				</ul>
				<ShowMore of={steps} />
			</Fold>
		</div>
	{/if}
	{#if message.actions.length > 0}
		<span class="answers">
			{#each message.actions as action (action.id)}
				<Button tone="secondary" onclick={() => onanswer(message, action.id)}>
					{action.label}
				</Button>
			{/each}
		</span>
	{/if}
	<span class="after">
		<Tooltip label={MESSAGES.remove}>
			<Button
				tone="ghost"
				icon="close"
				aria-label={MESSAGES.remove}
				onclick={() => onremove(message)}
			/>
		</Tooltip>
	</span>
</li>

<style>
	.message {
		display: grid;
		grid-template-columns: minmax(0, 1fr) auto;
		align-items: center;
		column-gap: var(--space-1);
		border-radius: var(--radius-md);
		transition: background-color var(--dur-instant) var(--ease);
	}

	.message:focus-within {
		background-color: var(--sift-surface-3);
	}

	@media (hover: hover) {
		.message:hover {
			background-color: var(--sift-surface-3);
		}
	}

	.open {
		grid-area: 1 / 1;
		min-inline-size: 0;
		display: flex;
		align-items: flex-start;
		gap: var(--space-3);
		min-block-size: var(--touch-target);
		padding: var(--space-2);
		color: inherit;
		text-decoration: none;
	}

	.open:focus-visible {
		outline: var(--focus-outline);
		outline-offset: calc(var(--focus-width) * -1);
	}

	.glyph {
		flex: none;
		display: grid;
		place-items: center;
		inline-size: var(--control-height);
		block-size: var(--control-height);
		border-radius: var(--radius-full);
		background: var(--sift-surface-3);
		color: var(--sift-ink-2);
	}

	.words {
		flex: 1;
		min-inline-size: 0;
		display: grid;
	}

	.sentence {
		color: var(--sift-ink-2);
		overflow-wrap: anywhere;
	}

	.named {
		font-weight: 600;
		color: var(--sift-ink);
	}

	.unread .sentence {
		color: var(--sift-ink);
		font-weight: 600;
	}

	.unread .named {
		font-weight: 700;
	}

	.when {
		font: var(--text-label);
		color: var(--sift-ink-3);
		font-variant-numeric: tabular-nums;
	}

	.dot {
		flex: none;
		align-self: center;
		inline-size: var(--space-2);
		block-size: var(--space-2);
		border-radius: var(--radius-full);
		background: var(--sift-accent);
	}

	.after {
		grid-area: 1 / 2;
		padding-inline-end: var(--space-1);
	}

	.answers,
	.each {
		grid-area: 2 / 1 / auto / -1;
		padding: 0 var(--space-2) var(--space-2)
			calc(var(--space-2) + var(--control-height) + var(--space-3));
	}

	.answers {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-2);
	}

	.each {
		font: var(--text-label);
	}

	.each :global(.fold) {
		margin-block: 0;
	}

	.listed {
		margin: 0 0 var(--space-1);
		color: var(--sift-ink-3);
	}

	.each ul {
		display: grid;
		gap: var(--space-1);
		margin: 0 0 var(--space-2);
		padding: 0;
		list-style: none;
	}

	.each li {
		min-inline-size: 0;
		overflow-wrap: anywhere;
	}

	.each a {
		color: var(--sift-accent-text);
		text-decoration: none;
		text-underline-offset: 2px;
		border-radius: var(--radius-sm);
	}

	.each a:hover,
	.each a:focus-visible {
		text-decoration: underline;
	}

	@media (pointer: coarse) {
		.each :global(.fold > summary) {
			min-block-size: var(--touch-target);
			align-content: center;
		}

		.each a {
			display: block;
			min-block-size: var(--touch-target);
			align-content: center;
		}
	}
</style>
