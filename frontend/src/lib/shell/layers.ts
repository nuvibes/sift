export function keystrokeIsUnanswered(event: KeyboardEvent): boolean {
	return !event.defaultPrevented;
}

export function answerEscape(answer: () => void): () => void {
	const last = (event: KeyboardEvent) => {
		if (event.key !== 'Escape' || !keystrokeIsUnanswered(event)) return;
		event.preventDefault();
		answer();
	};
	const join = () => {
		document.removeEventListener('keydown', last);
		document.addEventListener('keydown', last, { once: true });
	};
	window.addEventListener('keydown', join, true);
	return () => {
		window.removeEventListener('keydown', join, true);
		document.removeEventListener('keydown', last);
	};
}
