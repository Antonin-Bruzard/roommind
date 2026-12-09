import { css } from "lit";

/** Shared look of the fork's forms: wake card and guest settings (Figma frames 3:3, 6:484). */
export const forkFormStyles = css`
  :host {
    display: block;
    min-width: 0;
  }

  ha-card {
    overflow: hidden;
    padding-bottom: var(--rs-space-2);
  }

  .body {
    display: flex;
    flex-direction: column;
    gap: var(--rs-space-4);
    padding: var(--rs-space-1) var(--rs-space-4) var(--rs-space-4);
  }

  h4 {
    margin: 0;
    font-size: var(--rs-font-lg);
    font-weight: 500;
    line-height: 20px;
  }

  p {
    margin: 0;
    font-size: var(--rs-font-sm);
    line-height: 18px;
    color: var(--secondary-text-color);
  }

  .grow {
    flex: 1;
    min-width: 0;
  }

  .group-head,
  .duration {
    display: flex;
    align-items: center;
    gap: var(--rs-space-3);
  }

  .badge,
  .avatar {
    flex: none;
    display: grid;
    place-items: center;
    border-radius: 50%;
    background: var(--rs-fill-primary);
    color: var(--primary-color);
  }

  .badge {
    width: 40px;
    height: 40px;
    --mdc-icon-size: 20px;
  }

  .avatar {
    width: 28px;
    height: 28px;
    --mdc-icon-size: 18px;
  }

  .avatar.big {
    width: 40px;
    height: 40px;
    background: var(--rs-fill);
    color: var(--secondary-text-color);
  }

  .banner {
    display: flex;
    align-items: flex-start;
    gap: var(--rs-space-3);
    padding: var(--rs-space-3) var(--rs-space-4);
    border-radius: var(--rs-radius-sm);
    font-size: var(--rs-font-sm);
    --mdc-icon-size: 20px;
  }

  .banner b {
    display: block;
    font-size: var(--rs-font-md);
    font-weight: 500;
    color: var(--primary-text-color);
  }

  .banner span {
    color: var(--secondary-text-color);
  }

  .banner.info {
    background: var(--rs-fill-primary);
  }

  .banner.info ha-icon {
    color: var(--primary-color);
  }

  .banner.neutral {
    background: var(--rs-fill);
  }

  .banner.warn {
    background: color-mix(in srgb, var(--rs-warn) 14%, transparent);
  }

  .banner.warn ha-icon {
    color: var(--rs-warn);
  }

  .banner.error {
    background: color-mix(in srgb, var(--rs-err) 14%, transparent);
  }

  .banner.error ha-icon,
  .banner.error b {
    color: var(--rs-err-text);
  }

  .person,
  .room {
    display: flex;
    flex-direction: column;
    gap: var(--rs-space-2);
    padding: var(--rs-space-3);
    border: 1px solid var(--rs-border);
    border-radius: var(--rs-radius-sm);
  }

  .person header,
  .room header {
    display: flex;
    align-items: center;
    gap: var(--rs-space-3);
  }

  .person header b,
  .room header b {
    display: block;
    font-size: var(--rs-font-md);
    font-weight: 500;
  }

  .person header span,
  .room header span {
    font-size: var(--rs-font-xs);
    color: var(--secondary-text-color);
  }

  .person header span.ok {
    color: var(--rs-ok-text);
  }

  .source-row {
    display: flex;
    align-items: flex-start;
    gap: var(--rs-space-1);
  }

  .source-row ha-entity-picker,
  .room ha-entity-picker {
    flex: 1;
    min-width: 0;
  }

  ha-entity-picker,
  ha-area-picker {
    display: block;
    border-radius: 8px;
  }

  ha-entity-picker.bad,
  ha-area-picker.bad {
    outline: 2px solid var(--rs-err);
  }

  ha-entity-picker.warn {
    outline: 2px solid var(--rs-warn);
  }

  .msg {
    display: flex;
    align-items: center;
    gap: 6px;
    padding: 0 var(--rs-space-3);
    font-size: var(--rs-font-xs);
    --mdc-icon-size: 14px;
  }

  .msg.error {
    color: var(--rs-err-text);
  }

  .msg.warn {
    color: var(--rs-warn-text);
  }

  button {
    font: inherit;
    cursor: pointer;
    color: var(--primary-color);
    background: none;
    border: none;
    touch-action: manipulation;
  }

  button:focus-visible,
  input:focus-visible {
    outline: 2px solid var(--primary-color);
    outline-offset: 2px;
  }

  button.icon {
    flex: none;
    width: 40px;
    height: 40px;
    border-radius: 50%;
    color: var(--secondary-text-color);
    display: grid;
    place-items: center;
    --mdc-icon-size: 20px;
  }

  button.icon:hover {
    background: var(--rs-fill);
  }

  button.text {
    align-self: flex-start;
    display: inline-flex;
    align-items: center;
    gap: 6px;
    min-height: 40px;
    padding: 0 var(--rs-space-3);
    font-size: var(--rs-font-md);
    font-weight: 500;
    --mdc-icon-size: 18px;
  }

  button.outline {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    min-height: 36px;
    padding: 0 var(--rs-space-4);
    border: 1px solid var(--rs-border-strong);
    border-radius: 18px;
    font-size: var(--rs-font-md);
    --mdc-icon-size: 18px;
  }

  .empty {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: var(--rs-space-2);
    padding: var(--rs-space-6) var(--rs-space-4);
    border: 1px solid var(--rs-border);
    border-radius: var(--rs-radius-sm);
    text-align: center;
  }

  .empty b {
    font-size: var(--rs-font-md);
    font-weight: 500;
  }

  .empty ha-entity-picker,
  .empty ha-area-picker {
    width: 100%;
  }

  .times {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: var(--rs-space-3);
  }

  label.time,
  label.date {
    display: flex;
    flex-direction: column;
    gap: 2px;
    padding: 6px var(--rs-space-3);
    border-radius: 8px 8px 0 0;
    border-bottom: 1px solid var(--rs-border-strong);
    background: var(--rs-fill);
    font-size: var(--rs-font-xs);
    color: var(--secondary-text-color);
  }

  label.bad {
    border-bottom: 2px solid var(--rs-err);
    color: var(--rs-err-text);
  }

  label input {
    font: inherit;
    font-size: var(--rs-font-lg);
    color: var(--primary-text-color);
    background: transparent;
    border: none;
    padding: 0;
    min-width: 0;
    color-scheme: light dark;
  }

  rs-stepper.bad {
    --rs-border: var(--rs-err);
  }

  @media (max-width: 600px) {
    .duration {
      flex-wrap: wrap;
    }
  }
`;

export const forkGuestExtraStyles = css`
  :host {
    display: flex;
    flex-direction: column;
    gap: var(--rs-space-4);
  }

  .banner.ok {
    background: color-mix(in srgb, var(--rs-ok) 14%, transparent);
    padding: var(--rs-space-2) var(--rs-space-3);
    align-items: center;
  }

  .banner.ok ha-icon {
    color: var(--rs-ok);
    --mdc-icon-size: 16px;
  }

  .banner.ok b {
    font-size: var(--rs-font-sm);
  }

  .note {
    display: flex;
    align-items: flex-start;
    gap: var(--rs-space-2);
    padding: 0 var(--rs-space-1);
    --mdc-icon-size: 16px;
  }
`;
