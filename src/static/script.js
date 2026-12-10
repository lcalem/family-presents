"use strict";


function submitGift(form) {

    var xhr = new XMLHttpRequest();
    xhr.onload = function(){ alert (xhr.responseText); }
    xhr.onerror = function(){ alert (xhr.responseText); }
    xhr.open(form.method, form.action, true);
    // xhr.setRequestHeader("Content-Type", "application/json");
    var data = new FormData(form)

    console.log(data)
    xhr.send(data);
    return false;
}

function popError(message) {
    var alert = document.getElementById('message');
    var alertMessage = document.getElementById('actual-message');
    alertMessage.textContent = message;
    alert.style.display = 'block';
}

function popDeleteGift(gift_id, gift_name) {
    var alert = document.getElementById('message');
    var alertMessage = document.getElementById('actual-message');
    // textContent, not innerHTML: the title is shown as text, never run as HTML
    alertMessage.textContent = 'Êtes-vous sûr.e de vouloir supprimer le souhait "' + gift_name + '" ?';

    var deleteForm = document.getElementById('delete-gift-form');
    deleteForm.action = '/deletegift/' + encodeURIComponent(gift_id);

    alert.style.display = 'block';

}

function hideError() {
    var alert = document.getElementById('message');
    alert.style.display = 'none';
}

function participate(btn_id) {
    var btnParticipate = document.getElementById('btn-participate-' + btn_id);
    var divGift = document.getElementById('div-gift-' + btn_id);

    btnParticipate.style.display = 'none';
    divGift.style.display = 'flex';
}

function checkNumber(evt, gift_remaining_price) {
    var charCode = (evt.which) ? evt.which : event.keyCode
    if (charCode > 31 && (charCode < 48 || charCode > 57))
        return false;
    return true;
}

var span = document.querySelectorAll('.contrib-highlight');
for (var i = span.length; i--;) {
    (function () {
        var t;
        span[i].onmouseover = function () {
            hideAll();
            clearTimeout(t);
            this.className = 'contrib-highlight-on';
        };
        span[i].onmouseout = function () {
            var self = this;
            t = setTimeout(function () {
                self.className = 'contrib-highlight';
            }, 300);
        };
    })();
}

function highlightOn() {
    hideAll();
    clearTimeout(t);
    this.className = 'contrib-highlight-on';
};

function highlightoff() {
    var self = this;
    t = setTimeout(function () {
        self.className = 'contrib-highlight';
    }, 300);
};

function hideAll() {
    for (var i = span.length; i--;) {
        span[i].className = 'contrib-highlight';
    }
};

// function gift(div_id, gift_id, gift_price) {
//     hideError();
//     var amount = document.getElementById('gift-amount-' + div_id.toString()).value;

//     if (isNaN(amount)) {
//         popError("Veuillez entrer un nombre valide !")
//         return false;
//     }
//     if (amount == 0) {
//         popError("Impossible de participer à hauteur de 0€ !")
//         return false;
//     }
//     // if (amount > gift_price) {
//     //     popError("Impossible de participer plus que le prix du cadeau !")
//     //     return false;
//     // }

//     console.log("participating " + amount.toString() + " to gift " + gift_id);
//     const url = "/participate";
//     fetch(url, {
//         method : "POST",
//         headers: {
//             'Accept': 'application/json',
//             'Content-Type': 'application/json'
//         },
//         body : JSON.stringify({
//             participation : amount,
//             gift_id : gift_id.toString()
//         })
//     }).then(
//         error => popError(error.text())
//         // same as function(response) {return response.text();}
//     ).then(
//         html => console.log(html)
//     );

// }

// ---------------------------------------------------------------------------
// Image field of the add / update gift forms.
// Besides typing a link, people can paste an image (right click > "Copy image",
// screenshots...), drop an image file on the field or pick a file. The image is
// put in the field as a data: URL, which the server stores like any other image.
// Big pictures are shrunk first: gift cards only show them at 260x250.

var IMAGE_MAX_SIDE = 1000;
var IMAGE_KEEP_AS_IS_BYTES = 300 * 1024;

function readFileAsDataURL(file) {
    return new Promise(function (resolve, reject) {
        var reader = new FileReader();
        reader.onload = function () { resolve(reader.result); };
        reader.onerror = function () { reject(reader.error); };
        reader.readAsDataURL(file);
    });
}

function loadImage(src) {
    return new Promise(function (resolve, reject) {
        var img = new Image();
        img.onload = function () { resolve(img); };
        img.onerror = reject;
        img.src = src;
    });
}

function imageFileToDataURL(file) {
    return readFileAsDataURL(file).then(function (dataURL) {
        if (file.type === 'image/svg+xml') {
            return dataURL;  // vector image: keep it as is
        }
        return loadImage(dataURL).then(function (img) {
            var scale = Math.min(1, IMAGE_MAX_SIDE / Math.max(img.naturalWidth, img.naturalHeight));
            if (scale === 1 && file.size <= IMAGE_KEEP_AS_IS_BYTES) {
                return dataURL;  // small enough (also keeps GIF animations)
            }
            var canvas = document.createElement('canvas');
            canvas.width = Math.max(1, Math.round(img.naturalWidth * scale));
            canvas.height = Math.max(1, Math.round(img.naturalHeight * scale));
            canvas.getContext('2d').drawImage(img, 0, 0, canvas.width, canvas.height);
            // WebP keeps transparency; browsers that can't encode it fall back to PNG
            return canvas.toDataURL('image/webp', 0.85);
        });
    });
}

function firstImageFile(fileList) {
    for (var i = 0; fileList && i < fileList.length; i++) {
        if (fileList[i] && fileList[i].type.indexOf('image/') === 0) {
            return fileList[i];
        }
    }
    return null;
}

function clipboardImageFile(clipboardData) {
    if (!clipboardData) {
        return null;
    }
    var file = firstImageFile(clipboardData.files);
    if (file) {
        return file;
    }
    var items = clipboardData.items || [];
    for (var i = 0; i < items.length; i++) {
        if (items[i].kind === 'file' && items[i].type.indexOf('image/') === 0) {
            return items[i].getAsFile();
        }
    }
    return null;
}

function setupImageField() {
    var input = document.getElementById('imageLink');
    var fileInput = document.getElementById('imageFile');
    var preview = document.getElementById('imagePreview');
    var help = document.getElementById('imageHelp');
    if (!input) {
        return;
    }
    var defaultHelp = help ? help.innerHTML : '';

    function setHelp(message, isError) {
        if (!help) {
            return;
        }
        help.textContent = message || '';
        if (!message) {
            help.innerHTML = defaultHelp;
        }
        help.className = 'form-text ' + (isError ? 'text-danger' : 'text-muted');
    }

    function updatePreview() {
        var value = input.value.trim();
        if (!preview) {
            return;
        }
        if (/^(data:image\/|https?:\/\/|\/\/)/i.test(value)) {
            preview.onload = function () { preview.hidden = false; };
            preview.onerror = function () { preview.hidden = true; };
            preview.src = value;
        } else {
            preview.hidden = true;
            preview.removeAttribute('src');
        }
    }

    function useFile(file) {
        setHelp('Chargement de l\'image…');
        imageFileToDataURL(file).then(function (dataURL) {
            input.value = dataURL;
            setHelp('Image prête (' + Math.round(dataURL.length * 3 / 4 / 1024) + ' Ko). Elle sera enregistrée avec le souhait.');
            updatePreview();
        }, function () {
            setHelp('Votre navigateur ne sait pas lire ce format d\'image. Essayez une capture d\'écran ou une image JPEG / PNG.', true);
        });
    }

    input.addEventListener('paste', function (e) {
        var file = clipboardImageFile(e.clipboardData);
        if (file) {
            e.preventDefault();
            useFile(file);
        }
    });

    input.addEventListener('input', function () {
        setHelp('');
        updatePreview();
    });

    input.addEventListener('dragover', function (e) {
        if (e.dataTransfer && Array.prototype.indexOf.call(e.dataTransfer.types || [], 'Files') !== -1) {
            e.preventDefault();
        }
    });

    input.addEventListener('drop', function (e) {
        var file = e.dataTransfer && firstImageFile(e.dataTransfer.files);
        if (file) {
            e.preventDefault();
            useFile(file);
        }
    });

    if (fileInput) {
        fileInput.addEventListener('change', function () {
            var file = firstImageFile(fileInput.files);
            if (file) {
                useFile(file);
            }
            fileInput.value = '';
        });
    }

    updatePreview();
}

document.addEventListener('DOMContentLoaded', setupImageField);


// Gift cards with notes: turn the card to show / hide the notes on its back.
function flipGift(index, showNotes) {
    var card = document.getElementById('gift-card-' + index);
    if (!card) {
        return;
    }
    card.classList.toggle('flipped', showNotes);
    // move the focus to the visible face for keyboard users, once it can take it
    var target = card.querySelector(showNotes ? '.gift-notes-back' : '.gift-notes-btn');
    var tries = 0;
    (function focusWhenVisible() {
        if (!target || tries++ > 40) {
            return;
        }
        if (getComputedStyle(target).visibility === 'visible') {
            target.focus();
        } else {
            setTimeout(focusWhenVisible, 25);
        }
    })();
}


// Phones: show / hide the left menu with the "Menu" button of the header.
function toggleMenu() {
    var panel = document.getElementById('leftpanel');
    var button = document.getElementById('menu-toggle-btn');
    if (!panel) {
        return;
    }
    var open = panel.classList.toggle('open');
    if (button) {
        button.setAttribute('aria-expanded', open ? 'true' : 'false');
    }
}
