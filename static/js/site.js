document.addEventListener('click', function (event) {
  if (!(event.target instanceof Element)) return;
  const button = event.target.closest('[data-password-toggle]');
  if (!button) return;
  const field = button.closest('form')?.querySelector('input[name="password"]');
  if (!field) return;
  field.type = field.type === 'password' ? 'text' : 'password';
  button.textContent = field.type === 'password' ? 'Показати пароль' : 'Приховати пароль';
});
document.addEventListener('submit', function (event) {
  if (event.target instanceof HTMLFormElement && event.target.dataset.confirm &&
      !window.confirm(event.target.dataset.confirm)) event.preventDefault();
});
