import { render, screen } from '@testing-library/react';
import { expect, it } from 'vitest';
import { SceneStudy } from './SceneStudy';
import study from '../../../docs/evaluation/scene-study/floodnet-challenge.scores.json';

it('only associates measurements with the evaluated graph and matches the recorded counts', () => {
  const { container, rerender } = render(<SceneStudy digest={'0'.repeat(64)} />);
  expect(container.textContent).toBe('');
  rerender(<SceneStudy digest={study.sha256} />);
  expect(screen.getByText(/Experimental scene classifier · Unsuitable for decisions/)).toBeTruthy();
  expect(screen.getByText(/39\/330 correct/)).toBeTruthy();
  expect(study.scores.confusion.flat().reduce((a,b)=>a+b,0)).toBe(study.predictions.length);
  expect(screen.getByText('113')).toBeTruthy();
  expect(screen.getByText(/uncalibrated/)).toBeTruthy();
});
