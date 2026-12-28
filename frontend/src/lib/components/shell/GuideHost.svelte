<script lang="ts">
	/* NOT ON THE GALLERY: the one place the layout draws a Guide step; the step is drawn there.
	 *
	 * Offers each tour that is on where it starts, to the User it is for, and draws the step that
	 * is walking, with a ring on the control it points at.
	 */
	import { page } from '$app/state';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import GuideStep from '$lib/components/common/GuideStep.svelte';
	import { session } from '$lib/shell/session.svelte';
	import { dialogs } from '$lib/tips/dialogs.svelte';
	import { anchorOf, guide } from '$lib/tips/guide.svelte';
	import { shellOffers, standsAside } from '$lib/tips/tours';

	$effect(() => {
		const here = page.url.pathname;
		const viewer = session.viewer;
		if (!viewer || viewer.locked === true) return;
		const who = viewer.role === 'admin' ? 'admin' : 'guest';
		for (const id of shellOffers(who, here)) void guide.offer(id);
	});

	/* A file's view, Settings or a dialog open over the page covers what a step points at: the tour
	   stands aside, and is at the same step when the page is back. */
	const walking = $derived(standsAside(page.state) ? null : guide.step);
	const anchor = $derived(walking ? anchorOf(walking) : null);
	const step = $derived(dialogs.cover(anchor) ? null : walking);

	/* The ring says which control the step means; nothing else on the page is dimmed or held. */
	$effect(() => {
		const ringed = step ? anchor : null;
		ringed?.setAttribute('data-tip-ring', '');
		return () => ringed?.removeAttribute('data-tip-ring');
	});

	/* A tap beside the card on a phone ends the tour, and still does what it was for. Told on the
	   way up, so a scroll that starts there (which the browser cancels) leaves the step standing. */
	let began = false;
	const beside = (event: PointerEvent) =>
		phoneWidth.yes &&
		step !== null &&
		!(event.target instanceof Element && event.target.closest('.card.step'));

	function lifted(event: PointerEvent): void {
		if (began && beside(event)) guide.end();
		began = false;
	}
</script>

<svelte:window
	onpointerdowncapture={(event) => (began = beside(event))}
	onpointerupcapture={lifted}
	onpointercancelcapture={() => (began = false)}
/>

{#if step}
	<GuideStep
		mark={step.mark}
		heading={step.heading}
		sentence={step.sentence}
		at={guide.at}
		count={guide.count}
		{anchor}
		placement={step.placement}
		onnext={() => guide.next()}
		onback={() => guide.back()}
		ondismiss={() => guide.end()}
	/>
{/if}
