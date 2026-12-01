// Leave the initials underneath when the provider's image is no longer available.
function hideMissingPhoto(image) {
  if (image.matches?.(".project-cover img")) image.parentElement.hidden = true;
  else if (image.matches?.(".member-photo, .card-photo, .account-photo")) image.hidden = true;
}
document.addEventListener("error", event => hideMissingPhoto(event.target), true);
document.querySelectorAll("img.member-photo, .account-photo, .project-cover img").forEach(image => {
  if (image.complete && !image.naturalWidth) hideMissingPhoto(image);
});
