import { forwardRef, useEffect } from 'react';
import type { ComponentProps, ComponentPropsWithoutRef, ElementRef, ReactNode } from 'react';
import { ThemeProvider as EmotionThemeProvider } from '@emotion/react';
import * as DesignSystem from '@databricks/design-system';
import { FormattedMessage } from 'react-intl';

import { PATTERN_FLY_TOKEN_TRANSLATION } from '../../common/styles/patternfly/patternflyTokenTranslation';

export * from '@databricks/design-system';

const ReapplyPatternFlyTheme = ({ children }: { children?: ReactNode }) => (
  <EmotionThemeProvider theme={PATTERN_FLY_TOKEN_TRANSLATION}>{children}</EmotionThemeProvider>
);

export const ApplyDesignSystemContextOverrides: typeof DesignSystem.ApplyDesignSystemContextOverrides = ({
  children,
  ...props
}) => (
  <DesignSystem.ApplyDesignSystemContextOverrides {...props}>
    <ReapplyPatternFlyTheme>{children}</ReapplyPatternFlyTheme>
  </DesignSystem.ApplyDesignSystemContextOverrides>
);

const DrawerContent = ({ children, title, footer, ...props }: ComponentProps<typeof DesignSystem.Drawer.Content>) => (
  <DesignSystem.Drawer.Content
    {...props}
    title={
      title === undefined || typeof title === 'string' ? (
        title
      ) : (
        <ReapplyPatternFlyTheme>{title}</ReapplyPatternFlyTheme>
      )
    }
    footer={footer === undefined ? undefined : <ReapplyPatternFlyTheme>{footer}</ReapplyPatternFlyTheme>}
  >
    <ReapplyPatternFlyTheme>{children}</ReapplyPatternFlyTheme>
  </DesignSystem.Drawer.Content>
);

export const Drawer: typeof DesignSystem.Drawer = { ...DesignSystem.Drawer, Content: DrawerContent };

const MENU_VIEWPORT_MARGIN = 16;

const DropdownMenuContent = forwardRef<
  ElementRef<typeof DesignSystem.DropdownMenu.Content>,
  ComponentPropsWithoutRef<typeof DesignSystem.DropdownMenu.Content>
>(function DropdownMenuContent({ collisionPadding = MENU_VIEWPORT_MARGIN, ...props }, ref) {
  return <DesignSystem.DropdownMenu.Content ref={ref} collisionPadding={collisionPadding} {...props} />;
});

const DropdownMenuSubContent = forwardRef<
  ElementRef<typeof DesignSystem.DropdownMenu.SubContent>,
  ComponentPropsWithoutRef<typeof DesignSystem.DropdownMenu.SubContent>
>(function DropdownMenuSubContent({ collisionPadding = MENU_VIEWPORT_MARGIN, ...props }, ref) {
  return <DesignSystem.DropdownMenu.SubContent ref={ref} collisionPadding={collisionPadding} {...props} />;
});

// Matches "delete" as a whole word in a component id, e.g. `x.actions.delete` or `x.delete-button`
const DELETE_ACTION_ID = /(^|[._-])delete([._-]|$)/;

const DropdownMenuItem = forwardRef<
  ElementRef<typeof DesignSystem.DropdownMenu.Item>,
  ComponentPropsWithoutRef<typeof DesignSystem.DropdownMenu.Item>
>(function DropdownMenuItem(props, ref) {
  const isDanger = props.danger ?? DELETE_ACTION_ID.test(props.componentId);
  return <DesignSystem.DropdownMenu.Item ref={ref} data-danger={isDanger || undefined} {...props} />;
});

export const DropdownMenu: typeof DesignSystem.DropdownMenu = {
  ...DesignSystem.DropdownMenu,
  Content: DropdownMenuContent,
  SubContent: DropdownMenuSubContent,
  Item: DropdownMenuItem,
};

const EDIT_ACTION_ID = /(^|[._-])(edit|rename)([._-]|$)/;

// Page header menus are legacy menus whose items carry only a test id, so the icon and danger state come from it
const LegacyMenuItem = (props: ComponentProps<typeof DesignSystem.Menu.Item> & { 'data-testid'?: string }) => {
  const id = props['data-testid'] ?? '';
  const isDelete = DELETE_ACTION_ID.test(id);
  const icon = isDelete ? (
    <DesignSystem.TrashIcon />
  ) : EDIT_ACTION_ID.test(id) ? (
    <DesignSystem.PencilIcon />
  ) : undefined;
  return <DesignSystem.Menu.Item icon={icon} data-danger={isDelete || undefined} {...props} />;
};

const LegacyMenu = (props: ComponentProps<typeof DesignSystem.Menu>) => <DesignSystem.Menu {...props} />;

export const Menu: typeof DesignSystem.Menu = Object.assign(LegacyMenu, {
  ...DesignSystem.Menu,
  Item: LegacyMenuItem as unknown as typeof DesignSystem.Menu.Item,
});

export const Modal: typeof DesignSystem.Modal = (props) => {
  const needsCancel =
    props.footer === undefined &&
    props.okText !== undefined &&
    props.cancelText === undefined &&
    props.onCancel !== undefined;
  // Some delete dialogs do not mark their confirm button as destructive, so a plain "Delete" label does it
  const isDelete = typeof props.okText === 'string' && props.okText.trim().toLowerCase() === 'delete';
  return (
    <DesignSystem.Modal
      {...props}
      okButtonProps={isDelete ? { danger: true, ...props.okButtonProps } : props.okButtonProps}
      cancelText={
        needsCancel ? (
          <FormattedMessage defaultMessage="Cancel" description="Default cancel button in the footer of a dialog" />
        ) : (
          props.cancelText
        )
      }
    />
  );
};

export const PageWrapper: typeof DesignSystem.PageWrapper = (props) => (
  <DesignSystem.PageWrapper data-mlflow-ui="page-wrapper" {...props} />
);

// A PF typeahead menu is as wide as its input, so that is the default here. The design system's own
// minimum width would make the menu wider than a narrow input, so it only applies when asked for.
export const TypeaheadComboboxMenu = forwardRef<
  ElementRef<typeof DesignSystem.TypeaheadComboboxMenu>,
  ComponentPropsWithoutRef<typeof DesignSystem.TypeaheadComboboxMenu>
>(function TypeaheadComboboxMenu({ matchTriggerWidth = true, minWidth, ...props }, ref) {
  const { floatingUiRefs, setInputWidth } = DesignSystem.useTypeaheadComboboxContext();

  // The design system measures the input once, so the menu would keep that width when the input is resized
  useEffect(() => {
    const input = floatingUiRefs?.domReference.current;
    if (!matchTriggerWidth || !input || !setInputWidth) {
      return undefined;
    }
    const observer = new ResizeObserver(() => setInputWidth(input.getBoundingClientRect().width));
    observer.observe(input);
    return () => observer.disconnect();
  }, [matchTriggerWidth, floatingUiRefs, setInputWidth]);

  return (
    <DesignSystem.TypeaheadComboboxMenu
      ref={ref}
      matchTriggerWidth={matchTriggerWidth}
      minWidth={minWidth ?? (matchTriggerWidth ? 0 : undefined)}
      data-match-trigger-width={matchTriggerWidth || undefined}
      {...props}
    />
  );
}) as typeof DesignSystem.TypeaheadComboboxMenu;

export const Tag: typeof DesignSystem.Tag = forwardRef<
  HTMLDivElement,
  ComponentPropsWithoutRef<typeof DesignSystem.Tag>
>(function Tag(props, ref) {
  return <DesignSystem.Tag ref={ref} data-tag-color={props.color} {...props} />;
});
