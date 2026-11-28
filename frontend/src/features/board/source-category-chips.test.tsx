// @vitest-environment jsdom

import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { SourceCategoryChips } from './source-category-chips';

afterEach(cleanup);

describe('SourceCategoryChips', () => {
  it('keeps Founding with the board filters even before source counts load', () => {
    render(
      <SourceCategoryChips
        counts={undefined}
        selected={null}
        onSelect={() => {}}
        foundingOnly={false}
        onFoundingToggle={() => {}}
        contractOnly={false}
        onContractToggle={() => {}}
      />,
    );

    expect(screen.getByRole('button', { name: 'Founding' }).getAttribute('aria-pressed')).toBe(
      'false',
    );
  });

  it('lets Founding compose with a selected source category', () => {
    const onFoundingToggle = vi.fn();
    render(
      <SourceCategoryChips
        counts={{ vc: 12, crypto: 4 }}
        selected="vc"
        onSelect={() => {}}
        foundingOnly
        onFoundingToggle={onFoundingToggle}
        contractOnly={false}
        onContractToggle={() => {}}
      />,
    );

    expect(screen.getByRole('button', { name: 'Founding' }).getAttribute('aria-pressed')).toBe(
      'true',
    );
    expect(
      screen.getByRole('button', { name: /VC portfolios/ }).getAttribute('aria-pressed'),
    ).toBe('true');
    fireEvent.click(screen.getByRole('button', { name: 'Founding' }));
    expect(onFoundingToggle).toHaveBeenCalledOnce();
  });

  it('clears a selected source when its chip is clicked again', () => {
    const onSelect = vi.fn();
    render(
      <SourceCategoryChips
        counts={{ remote: 9 }}
        selected="remote"
        onSelect={onSelect}
        foundingOnly={false}
        onFoundingToggle={() => {}}
        contractOnly={false}
        onContractToggle={() => {}}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: /Remote/ }));
    expect(onSelect).toHaveBeenCalledWith(null);
  });

  it('labels startup as an employer and founding-seat shelf', () => {
    render(
      <SourceCategoryChips
        counts={{ startup: 7 }}
        selected={null}
        onSelect={() => {}}
        foundingOnly={false}
        onFoundingToggle={() => {}}
        contractOnly={false}
        onContractToggle={() => {}}
      />,
    );

    expect(screen.getByRole('button', { name: 'Startups & founding 7' })).toBeTruthy();
  });

  it('lets Contract compose with Founding and a source category', () => {
    const onContractToggle = vi.fn();
    render(
      <SourceCategoryChips
        counts={{ jobspy: 30 }}
        selected="jobspy"
        onSelect={() => {}}
        foundingOnly={false}
        onFoundingToggle={() => {}}
        contractOnly
        onContractToggle={onContractToggle}
      />,
    );

    expect(screen.getByRole('button', { name: 'Contract' }).getAttribute('aria-pressed')).toBe(
      'true',
    );
    expect(screen.getByRole('button', { name: 'Founding' }).getAttribute('aria-pressed')).toBe(
      'false',
    );
    fireEvent.click(screen.getByRole('button', { name: 'Contract' }));
    expect(onContractToggle).toHaveBeenCalledOnce();
  });
});
