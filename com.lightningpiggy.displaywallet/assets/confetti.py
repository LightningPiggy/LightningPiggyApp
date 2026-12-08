# This is a copy of LightningPiggyApp's confetti.py

import os
import time
import random
import lvgl as lv

from mpos import DisplayMetrics

class Confetti:
    """Manages confetti animation with physics simulation."""
    
    def __init__(self, screen, icon_path, asset_path, duration=10000):
        """
        Initialize the Confetti system.
        
        Args:
            screen: The LVGL screen/display object
            icon_path: Path to icon assets (e.g., "M:apps/com.lightningpiggy.displaywallet/")
            asset_path: Path to confetti assets (e.g., "M:apps/com.lightningpiggy.displaywallet/res/drawable-mdpi/")
            max_confetti: Maximum number of confetti pieces to display
        """
        self.screen = screen
        self.icon_path = icon_path
        self.asset_path = asset_path
        self.duration = duration
        self.max_confetti = 16
        
        # Physics constants
        self.GRAVITY = 100  # pixels/sec²
        # A burst of one picture, start(image_src), mixes sizes: each piece
        # gets a random size in this range, relative to the usual one...
        self.MIXED_SIZES = (0.4, 1.0)
        # ...except about one in LARGE_ONE_IN, which is larger. 1.5 shows a
        # 64 px or bigger picture at its own size, so it is never upscaled.
        self.LARGE_SIZES = (1.25, 1.5)
        self.LARGE_ONE_IN = 8
        
        # Screen dimensions
        self.screen_width = DisplayMetrics.width()
        self.screen_height = DisplayMetrics.height()
        
        # State
        self.is_running = False
        self.last_time = time.ticks_ms()
        self.confetti_pieces = []
        self.confetti_images = []
        self.default_srcs = []  # each image's usual picture, see _use_images
        self.image_src = None   # the picture every piece shows now, or None for the usual mix
        self.used_img_indices = set()
        self.update_timer = None  # Reference to LVGL timer for frame updates
        self.stop_timer = None    # One-shot LVGL timer that ends spawning
        
        # Spawn control
        self.spawn_timer = 0
        self.spawn_interval = 0.15  # seconds
        self.animation_start = 0
        
        # Pre-create LVGL image objects
        self._init_images()
    
    def _init_images(self):
        """Pre-create LVGL image objects for confetti."""
        asset_files = []
        dir_path = self.asset_path
        if dir_path.startswith("M:"):
            dir_path = dir_path[2:]
        try:
            # FAT32 (SD card) rejects directory paths ending with '/' for os.listdir().
            for entry in os.listdir(dir_path.rstrip("/") or "/"):
                name = entry[0] if isinstance(entry, tuple) else entry
                if name.lower().endswith(".png"):
                    asset_files.append(name)
        except OSError:
            pass

        # One icon image
        src = f"{self.icon_path}icon_64x64.png"
        img = lv.image(lv.layer_top())
        img.set_src(src)
        img.add_flag(lv.obj.FLAG.HIDDEN)
        self.confetti_images.append(img)
        self.default_srcs.append(src)

        # Rest are random images from asset_path
        for _ in range(self.max_confetti - 1):
            img = lv.image(lv.layer_top())
            src = f"{self.asset_path}{random.choice(asset_files)}" if asset_files else self.asset_path
            img.set_src(src)
            img.add_flag(lv.obj.FLAG.HIDDEN)
            self.confetti_images.append(img)
            self.default_srcs.append(src)

    def _use_images(self, image_src):
        """Point every piece at image_src, or back at its usual picture for
        None. Only call it while all pieces are hidden; it does nothing if the
        pictures are already the ones asked for."""
        if image_src == self.image_src:
            return
        for img, src in zip(self.confetti_images, self.default_srcs):
            img.set_src(image_src if image_src is not None else src)
        self.image_src = image_src

    def start(self, image_src=None):
        """Start the confetti animation.

        image_src: an image path that every piece of this burst shows, such
        as the Biiiit... cooooin! head; None (the default) for the usual mix
        of the app icon and the confetti pictures. A burst that is still
        spawning keeps its pictures.
        """
        if self.is_running:
            return
        
        self.is_running = True
        self.last_time = time.ticks_ms()
        self._clear_confetti()
        self._use_images(image_src)
        
        # Staggered spawn control
        self.spawn_timer = 0
        self.animation_start = time.ticks_ms() / 1000.0
        
        # Initial burst
        for _ in range(10):
            self._spawn_one()
        
        # One frame timer for all bursts. The previous burst's timer may still
        # be running: it stopped spawning, but its pieces still fall.
        if self.update_timer is None:
            self.update_timer = lv.timer_create(self._update_frame, 16, None) # max 60 fps = 16ms/frame

        # Stop spawning after duration
        self.stop_timer = lv.timer_create(self.stop, self.duration, None)
        self.stop_timer.set_repeat_count(1)

    def stop(self, timer=None):
        """Stop the confetti animation."""
        self.is_running = False
        # Stopped by hand, the burst's stop timer is still pending and would
        # cut the next burst short. Called by that timer, deleting it here is
        # safe: LVGL then skips its own delete.
        if self.stop_timer:
            self.stop_timer.delete()
            self.stop_timer = None
    
    def _clear_confetti(self):
        """Clear all confetti pieces from the screen."""
        for img in self.confetti_images:
            img.add_flag(lv.obj.FLAG.HIDDEN)
        self.confetti_pieces = []
        self.used_img_indices.clear()
    
    def _update_frame(self, timer):
        """Update frame for confetti animation. Called by LVGL timer."""
        current_time = time.ticks_ms()
        delta_time = time.ticks_diff(current_time, self.last_time) / 1000.0
        self.last_time = current_time
        
        # === STAGGERED SPAWNING ===
        if self.is_running:
            self.spawn_timer += delta_time
            if self.spawn_timer >= self.spawn_interval:
                self.spawn_timer = 0
                for _ in range(random.randint(1, 2)):
                    if len(self.confetti_pieces) < self.max_confetti:
                        self._spawn_one()
        
        # === UPDATE ALL PIECES ===
        new_pieces = []
        for piece in self.confetti_pieces:
            # Physics
            piece['age'] += delta_time
            piece['x'] += piece['vx'] * delta_time
            piece['y'] += piece['vy'] * delta_time
            piece['vy'] += self.GRAVITY * delta_time
            piece['rotation'] += piece['spin'] * delta_time
            piece['scale'] = max(0.3, 1.0 - (piece['age'] / piece['lifetime']) * 0.7) * piece['size']
            
            # Render
            img = self.confetti_images[piece['img_idx']]
            img.remove_flag(lv.obj.FLAG.HIDDEN)
            img.set_pos(int(piece['x']), int(piece['y']))
            img.set_rotation(int(piece['rotation'] * 10))
            orig = img.get_width()
            if orig >= 64:
                img.set_scale(int(256 * piece['scale'] / 1.5))
            elif orig < 32:
                img.set_scale(int(256 * piece['scale'] * 1.5))
            else:
                img.set_scale(int(256 * piece['scale']))
            
            # Death check
            dead = (
                piece['x'] < -60 or piece['x'] > self.screen_width + 60 or
                piece['y'] > self.screen_height + 60 or
                piece['age'] > piece['lifetime']
            )
            
            if dead:
                img.add_flag(lv.obj.FLAG.HIDDEN)
                self.used_img_indices.discard(piece['img_idx'])
            else:
                new_pieces.append(piece)
        
        self.confetti_pieces = new_pieces
        
        # Full stop when empty and paused
        if not self.confetti_pieces and not self.is_running:
            print("Confetti finished")
            if self.update_timer:
                self.update_timer.delete()
                self.update_timer = None
    
    def _piece_size(self):
        """A new piece's size, relative to the usual one: always 1.0 in the
        usual mix, mixed in a burst of one picture."""
        if self.image_src is None:
            return 1.0
        if random.randint(1, self.LARGE_ONE_IN) == 1:
            return random.uniform(*self.LARGE_SIZES)
        return random.uniform(*self.MIXED_SIZES)

    def _spawn_one(self):
        """Spawn a single confetti piece."""
        if not self.is_running:
            return
        
        # Find a free image slot
        for idx, img in enumerate(self.confetti_images):
            if img.has_flag(lv.obj.FLAG.HIDDEN) and idx not in self.used_img_indices:
                break
        else:
            return  # No free slot
        
        piece = {
            'img_idx': idx,
            'x': random.uniform(-50, self.screen_width + 50),
            'y': random.uniform(50, 100),  # Start above screen
            'vx': random.uniform(-80, 80),
            'vy': random.uniform(-150, 0),
            'spin': random.uniform(-500, 500),
            'age': 0.0,
            'lifetime': random.uniform(5.0, 10.0),  # Long enough to fill 10s
            'rotation': random.uniform(0, 360),
            'scale': 1.0,
            'size': self._piece_size()
        }
        self.confetti_pieces.append(piece)
        self.used_img_indices.add(idx)
