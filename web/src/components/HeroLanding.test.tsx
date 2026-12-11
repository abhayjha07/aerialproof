import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { HeroLanding } from './HeroLanding';

afterEach(cleanup);

it('keeps the preview interactive and opens the existing workflows only on action', () => {
  const open = vi.fn();
  const explore = vi.fn();
  render(<HeroLanding onOpenUpload={open} onExploreMission={explore} />);

  const compare = screen.getByRole('slider', { name: 'Original / ELA comparison' });
  fireEvent.change(compare, { target: { value: '73' } });
  expect(compare.getAttribute('aria-valuetext')).toBe('73% original, 27% ELA');
  expect(screen.getByText('Recorded sample preview')).toBeTruthy();
  expect(open).not.toHaveBeenCalled();
  expect(explore).not.toHaveBeenCalled();

  const opening = within(screen.getByRole('region', { name: 'Inspect and verify aerial imagery' }));
  fireEvent.click(opening.getByRole('button', { name: 'Inspect image' }));
  fireEvent.click(opening.getByRole('button', { name: 'Verify evidence bundle' }));
  fireEvent.click(opening.getByRole('link', { name: 'Explore a sample mission' }));
  expect(open.mock.calls).toEqual([['image'], ['bundle']]);
  expect(explore).toHaveBeenLastCalledWith();

  fireEvent.click(screen.getByRole('button', { name: /image forensics/i }));
  fireEvent.click(screen.getByRole('button', { name: /explore the provenance graph/i }));
  fireEvent.click(screen.getByRole('button', { name: /onnx model audit/i }));
  expect(explore.mock.calls).toEqual([[], ['forensics'], ['provenance'], ['model']]);
});
